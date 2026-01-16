from flask import Flask, request, render_template, redirect, session
from werkzeug.security import generate_password_hash, check_password_hash
import secrets
import html
import requests
from pytrends.request import TrendReq
from datetime import timedelta
import pymysql
pymysql.install_as_MySQLdb()

# ---------- DB接続 ----------
def connect():
    con=pymysql.connect(
        host="localhost",
        user="root",
        passwd="braveore519",
        db="sample",
        use_unicode=True,
        charset="utf8")
    return con

# ---------- Flask ----------
app = Flask(__name__)
app.secret_key = secrets.token_urlsafe(16)
app.permanent_session_lifetime=timedelta(minutes=60)

@app.route("/" ,methods=['GET', 'POST'])
def hello_world():
    return redirect("login")

# ---------- トップ（ランキング） ----------
@app.route("/index")
def index():
    url = "https://anicale.net/anime/ranking/"

    headers = {
        "User-Agent": "AnimeRankingApp/1.0"
    }

    try:
        res = requests.get(url, headers=headers, timeout=5)
        res.raise_for_status()
        html_text = res.text
    except:
        return render_template(
            "index.html",
            ranking=[{"title": "参考サイト情報を取得できませんでした", "score": 0}],
            fav_titles=set()
        )

    # ---------- HTML解析 ----------
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html_text, "html.parser")

    titles = []

    ranking_dls = soup.select("div.ranking-table dl")

    for dl in ranking_dls:
        title_tag = dl.select_one("dd.anime-title a")
        if title_tag:
            title = title_tag.get_text(strip=True)

            #追加：作品名の後処理
            title = title.split("(")[0]      # "(" 以降削除
            title = title.split(" ")[0]      # 半角スペース以降削除
            title = title.split("（")[0]
            title = title.split("　")[0]      #全角スペース
            title = title.strip()

            titles.append(title)

        if len(titles) == 10:
            break


    if not titles:
        return render_template(
            "index.html",
            ranking=[{"title": "作品名を取得できませんでした", "score": 0}],
            fav_titles=set()
        )


    # ---------- Google Trendsで比較 ----------
    pytrends = TrendReq(hl="ja-JP", tz=540)
    ranking1_5 = []
    ranking6_10 = []

    for title in titles[:5]:
        try:
            pytrends.build_payload([title], timeframe="now 7-d")
            data1 = pytrends.interest_over_time()
            score = int(data1[title].mean())
        except:
            score = 0

        ranking1_5.append({"title": title, "score": score})

        

    ranking1_5.sort(key=lambda x: x["score"], reverse=True)
    
    for title in titles[5:10]:
        try:
            pytrends.build_payload([title], timeframe="now 7-d")
            data2 = pytrends.interest_over_time()
            score = int(data2[title].mean())
        except:
            score = 0

        ranking6_10.append({"title": title, "score": score})


    ranking6_10.sort(key=lambda x: x["score"], reverse=True)
    
    # ---------- スコア調整（重要） ----------
    # ---------- 5位と6位を直接比較 ----------
    fifth = ranking1_5[-1]          # 5位
    sixth = ranking6_10[0]          # 元々の6位
    adjusted6_10 = []

    try:
        pytrends.build_payload(
            [fifth["title"], sixth["title"]],
            timeframe="now 7-d"
        )
        data = pytrends.interest_over_time()

        new_sixth_score = int(data[sixth["title"]].mean())
    except:
        new_sixth_score = sixth["score"]
    
    # 5位より小さい場合
    if new_sixth_score <= fifth["score"] and sixth["score"] > 0 and new_sixth_score > 0:
        ratio_A = new_sixth_score / sixth["score"]
        # ---------- 6〜10位のスコア調整 ----------
        # 6位
        adjusted6_10.append({
            "title": sixth["title"],
            "score": new_sixth_score
        })

        # 7〜10位（割合Aを適用）
        for item in ranking6_10[1:]:
            adjusted_score = int(item["score"] * ratio_A)
            adjusted_score = max(adjusted_score, 1)

            adjusted6_10.append({
                "title": item["title"],
                "score": adjusted_score
            })

    # 5位より大きい場合
    else:
        # ---------- 6〜10位のスコア調整 ----------
        adjusted_sixth_score = max(fifth["score"] - 3, 1)
        
        ratio_A = adjusted_sixth_score / new_sixth_score
        
        # 6位（再計算済み）
        adjusted6_10.append({
            "title": sixth["title"],
            "score": max(adjusted_sixth_score, 1)
        })

        # 7〜10位
        for item in ranking6_10[1:]:
            adjusted_score = int(item["score"] * ratio_A)
            adjusted_score = max(adjusted_score, 1)

            adjusted6_10.append({
                "title": item["title"],
                "score": adjusted_score
            })

    
    
    ranking = ranking1_5[:5] + adjusted6_10[:5]
    
    # ---------- お気に入り ----------
    fav_titles = set()
    if "user_id" in session:
        con = connect()
        cur = con.cursor()
        cur.execute(
            "SELECT title FROM favorite WHERE user_id=%(user_id)s",
            {"user_id": session["user_id"]}
        )
        fav_titles = {row[0] for row in cur}
        con.close()

    return render_template(
        "index.html",
        ranking=ranking,
        fav_titles=fav_titles
    )


# ---------- 新規登録 ----------
@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")
    else:
        email = request.form["email"]
        name = request.form["name"]
        passwd = generate_password_hash(request.form["passwd"])

        con = connect()
        cur = con.cursor()
        
        # --- メールアドレス重複チェック ---
        cur.execute("""
            SELECT * FROM users WHERE email=%(e)s
        """, {"e": email})

        data = []
        for row in cur:
            data.append(row)

        if len(data) != 0:
            con.close()
            return render_template("register.html", msg="既に存在するメールアドレスです")
        
        cur.execute("""
            INSERT INTO users (email,name,passwd)
            VALUES (%(e)s,%(n)s,%(p)s)
        """, {"e":email,"n":name,"p":passwd})
        con.commit()
        con.close()
        return redirect("login")

# ---------- ログイン ----------
@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "GET":
        session.clear()
        return render_template("login.html")
    else:
        email = request.form["email"]
        passwd = request.form["passwd"]

        con = connect()
        cur = con.cursor()
        cur.execute("""
            SELECT id, passwd, name, email
            FROM users
            WHERE email=%(e)s
        """, {"e": email})

        data = []
        for row in cur:
            # row = (id, passwd, name, email)
            data.append([row[0], row[1], row[2], row[3]])

        # --- ID（メール）が間違っている ---
        if len(data) == 0:
            con.close()
            return render_template("login.html", msg="メールアドレスが間違っています")

        # --- パスワードが正しい ---
        if check_password_hash(data[0][1], passwd):
            session["user_id"] = data[0][0]
            session["name"] = data[0][2]
            session["email"] = data[0][3]
            con.close()
            return redirect("mypage")

        # --- パスワードが間違っている ---
        else:
            con.close()
            return render_template("login.html", msg="パスワードが間違っています")


# ---------- マイページ ----------
@app.route("/mypage")
def mypage():
    if "user_id" not in session:
        return redirect("login")

    con = connect()
    cur = con.cursor()
    cur.execute("""
        SELECT title FROM favorite WHERE user_id=%(user_id)s
    """, {"user_id":session["user_id"]})

    fav = [row[0] for row in cur]
    con.close()

    return render_template("mypage.html",
        name=html.escape(session["name"]),
        fav=fav)

# ---------- お気に入り登録 ----------
@app.route("/favorite", methods=["POST"])
def favorite():
    if "user_id" not in session:
        return redirect("login")

    title = request.form["title"]

    con = connect()
    cur = con.cursor()
    
    # 重複チェック
    cur.execute("""
        SELECT id FROM favorite
        WHERE user_id=%(user_id)s AND title=%(t)s
    """, {"user_id": session["user_id"], "t": title})
    
    if cur.fetchone() is None:
        cur.execute("""
            INSERT INTO favorite (user_id,title)
            VALUES (%(user_id)s,%(t)s)
        """, {"user_id":session["user_id"],"t":title})
        con.commit()
    con.close()

    return redirect("mypage")

@app.route("/delete", methods=["POST"])
def favorite_delete():
    if "user_id" not in session:
        return redirect("login")

    title = request.form["title"]

    con = connect()
    cur = con.cursor()
    cur.execute("""
        DELETE FROM favorite
        WHERE user_id=%(user_id)s AND title=%(t)s
    """, {"user_id": session["user_id"], "t": title})
    con.commit()
    con.close()

    return redirect("mypage")


# ---------- ログアウト ----------
@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")

if __name__ == "__main__":
    app.run(host="0.0.0.0")

