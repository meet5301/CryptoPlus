from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from pymongo import MongoClient
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from bson import ObjectId
import random
import threading
import time
import os
from pymongo import MongoClient


app = Flask(__name__)
app.secret_key = "cryptoplus"

# ================= MONGODB =================
MONGO_URI = os.environ.get("mongodb+srv://CryptoPlus:CryptoPlus@cryptoplus.cgzxt7u.mongodb.net/cryptoplus?appName=CryptoPlus")
client = MongoClient(MONGO_URI)


db = client["cryptoplus"]
users_col = db["users"]
transfers_col = db["transfers"]
trades_col = db["trades"]
pl_col = db["profit_loss"]
sip_col = db["sip"]

# ================= COINS =================
COINS = {
    "ALP": "AlphaCoin",
    "VEC": "VectorCoin",
    "ORB": "OrbitCoin",
    "NVA": "NovaCoin",
    "PLS": "PulseCoin",
    "ZYN": "ZynexCoin",
    "QNT": "Quantia",
    "FLX": "Fluxon",
    "CRX": "Corex",
    "AXN": "Axion",
    "LUM": "Lumina",
    "PRM": "Prisma"
}


# ================= WALLET =================
def create_wallet():
    return {
        "cash": 100000,
        "coins": {c: 0 for c in COINS},
        "avg_price": {}
    }

# ================= ROOT =================
@app.route("/")
def index():
    return redirect(url_for("home"))

# ================= LOGIN =================
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = users_col.find_one({"email": request.form["email"]})
        if not user or not check_password_hash(user["password"], request.form["password"]):
            return render_template("login.html", error="Invalid login")
        session["user"] = user["email"]
        return redirect(url_for("home"))
    return render_template("login.html")

# ================= REGISTER =================
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        users_col.insert_one({
            "name": request.form["name"],
            "email": request.form["email"],
            "password": generate_password_hash(request.form["password"]),
            "wallet": create_wallet()
        })
        session["user"] = request.form["email"]
        return redirect(url_for("home"))
    return render_template("register.html")

# ================= HOME =================
@app.route("/home")
def home():
    prices = {c: random.randint(2000, 5000) for c in COINS}
    return render_template(
        "home.html",
        coins=COINS,
        prices=prices,
        user=session.get("user")
    )

# ================= API BUY / SELL =================
@app.route("/api/trade", methods=["POST"])
def api_trade():
    if "user" not in session:
        return jsonify({"error": "Login required"}), 401

    data = request.json or {}
    coin = data.get("coin")
    action = data.get("action")
    qty = int(data.get("qty", 1))
    stoploss = float(data.get("stoploss", 0))

    user = users_col.find_one({"email": session["user"]})

    # ================= BUY =================
    if action == "BUY":
        price = float(data.get("price", 0))
        cost = price * qty

        if user["wallet"]["cash"] < cost:
            return jsonify({"error": "Insufficient balance"}), 400

        # ✅ SAFE BUY (NO WALLET OVERWRITE)
        users_col.update_one(
            {"email": session["user"]},
            {
                "$inc": {
                    "wallet.cash": -cost,
                    f"wallet.coins.{coin}": qty
                }
            }
        )

        trade_id = trades_col.insert_one({
            "email": session["user"],
            "coin": coin,
            "buy_price": price,
            "qty": qty,
            "stoploss": stoploss,
            "status": "OPEN",
            "created_at": datetime.now()
        }).inserted_id

        pl_col.insert_one({
            "email": session["user"],
            "coin": coin,
            "trade_id": trade_id,
            "amount": 0,
            "status": "OPEN",
            "created_at": datetime.now()
        })

        return jsonify({"success": True})

    # ================= SELL =================
    trade = trades_col.find_one({
        "email": session["user"],
        "coin": coin,
        "status": "OPEN"
    })

    if not trade:
        return jsonify({"error": "No open trade"}), 400

    movement = random.uniform(-0.15, 0.15)
    sell_price = round(trade["buy_price"] * (1 + movement), 2)
    pnl = (sell_price - trade["buy_price"]) * trade["qty"]

    # ✅ SAFE SELL
    users_col.update_one(
        {"email": session["user"]},
        {
            "$inc": {
                f"wallet.coins.{coin}": -trade["qty"],
                "wallet.cash": sell_price * trade["qty"]
            }
        }
    )

    trades_col.update_one(
        {"_id": trade["_id"]},
        {"$set": {
            "status": "CLOSED",
            "sell_price": sell_price,
            "closed_at": datetime.now()
        }}
    )

    pl_col.update_one(
        {"trade_id": trade["_id"]},
        {"$set": {"amount": round(pnl, 2), "status": "CLOSED"}}
    )

    return jsonify({"success": True, "pnl": round(pnl, 2)})

# ================= STOPLOSS WATCHER =================
def stoploss_watcher():
    while True:
        for t in trades_col.find({"status": "OPEN"}):
            movement = random.uniform(-0.15, 0.05)
            current_price = round(t["buy_price"] * (1 + movement), 2)

            if t.get("stoploss", 0) > 0 and current_price <= t["stoploss"]:
                pnl = (current_price - t["buy_price"]) * t["qty"]

                # ✅ SAFE STOPLOSS UPDATE
                users_col.update_one(
                    {"email": t["email"]},
                    {
                        "$inc": {
                            f"wallet.coins.{t['coin']}": -t["qty"],
                            "wallet.cash": current_price * t["qty"]
                        }
                    }
                )

                trades_col.update_one(
                    {"_id": t["_id"]},
                    {"$set": {
                        "status": "CLOSED",
                        "sell_price": current_price,
                        "closed_at": datetime.now()
                    }}
                )

                pl_col.update_one(
                    {"trade_id": t["_id"]},
                    {"$set": {
                        "amount": round(pnl, 2),
                        "status": "CLOSED"
                    }}
                )
        time.sleep(5)

# ================= PORTFOLIO =================
@app.route("/portfolio")
def portfolio():
    if "user" not in session:
        return redirect(url_for("login"))

    user = users_col.find_one({"email": session["user"]})
    wallet = user["wallet"]

    # ================= RUNNING TRADES =================
    running_trades = []
    for t in trades_col.find({
        "email": session["user"],
        "status": "OPEN"
    }):
        live_price = random.randint(2000, 5000)
        pnl = (live_price - t["buy_price"]) * t["qty"]

        running_trades.append({
            "coin": t["coin"],
            "qty": t["qty"],
            "pnl": round(pnl, 2)
        })

    # ================= CLOSED TRADE HISTORY =================
    trade_history = list(pl_col.find({
        "email": session["user"],
        "status": "CLOSED"
    }))

    total_profit = sum(t["amount"] for t in trade_history if t["amount"] > 0)
    total_loss = abs(sum(t["amount"] for t in trade_history if t["amount"] < 0))

    # ================= SIP DATA =================
    active_sips = list(sip_col.find({
        "email": session["user"],
        "status": "ACTIVE"
    }))

    closed_sips = list(sip_col.find({
        "email": session["user"],
        "status": {"$in": ["CLOSED", "COMPLETED"]}
    }))

    # ================= SIP RETURNS =================
    sip_returns = []

    for sip in active_sips:
        if sip.get("executed_months", 0) == 0:
            continue

        total_invested = sip["total_invested"]
        units = sip["units"]

        if units <= 0:
            continue

        avg_price = total_invested / units
        current_price = random.randint(2000, 5000)
        current_value = units * current_price
        pnl = current_value - total_invested

        sip_returns.append({
            "coin": sip["coin"],
            "invested": round(total_invested, 2),
            "current": round(current_value, 2),
            "pnl": round(pnl, 2),
            "progress": f"{sip['executed_months']}/{sip['months']}",
            "status": sip["status"]
        })

    # ================= RENDER =================
    return render_template(
        "portfolio.html",
        user=session["user"],
        wallet=wallet,

        # trades
        running_trades=running_trades,
        trade_history=trade_history,
        total_profit=round(total_profit, 2),
        total_loss=round(total_loss, 2),

        # sip
        active_sips=active_sips,
        closed_sips=closed_sips,
        sip_returns=sip_returns
    )


# ================= WALLET (RESTORED) =================
@app.route("/wallet")
def wallet():
    if "user" not in session:
        return redirect(url_for("login"))

    user = users_col.find_one({"email": session["user"]})

    # 🔹 ONLY RUNNING TRADES
    running_trades = list(trades_col.find({
        "email": session["user"],
        "status": "OPEN"
    }))

    return render_template(
        "wallet.html",
        wallet=user["wallet"],
        coins=COINS,
        running_trades=running_trades,
        user=session.get("user")
    )


# ================= PROFILE (RESTORED) =================
@app.route("/profile")
def profile():
    if "user" not in session:
        return redirect(url_for("login"))

    email = session["user"]
    user_data = users_col.find_one({"email": email})

    sent = list(transfers_col.find({"sender": email}).sort("created_at", -1))
    received = list(transfers_col.find({"receiver": email}).sort("created_at", -1))

    return render_template(
        "profile.html",
        user=email,
        user_data=user_data,
        wallet=user_data["wallet"],
        sent_history=sent,
        receive_history=received
    )


# ================= CHART =================
@app.route("/chart")
def chart():
    if "user" not in session:
        return redirect(url_for("login"))

    user_data = users_col.find_one({"email": session["user"]})

    return render_template(
        "chart.html",
        user=session.get("user"),
        coins=COINS,
        wallet=user_data["wallet"]   # 👈 यही missing था
    )


# ================= SAVE SIP / ONE TIME =================
@app.route("/save-investment", methods=["POST"])
def save_investment():
    if "user" not in session:
        return redirect(url_for("login"))

    mode = request.form.get("mode")        # sip / onetime
    coin = request.form.get("coin")
    amount = int(request.form.get("amount", 0))
    months = int(request.form.get("months", 1))

    user = users_col.find_one({"email": session["user"]})
    wallet = user["wallet"]

    total = amount * months if mode == "sip" else amount

    if wallet["cash"] < total:
        return redirect(url_for("sip_page"))

    # 💰 Wallet cash minus
    wallet["cash"] -= total

    users_col.update_one(
        {"email": session["user"]},
        {"$set": {"wallet": wallet}}
    )

    # ✅ FIXED SIP DOC
    sip_col.insert_one({
        "email": session["user"],
        "mode": mode,
        "coin": coin,
        "amount": amount,
        "months": months,
        "total": total,

        # 🔐 REQUIRED FIELDS
        "total_invested": 0,
        "units": 0,
        "executed_months": 0,

        "status": "ACTIVE",
        "created_at": datetime.now()
    })

    return redirect(url_for("sip_page"))





    




@app.route("/sip/start", methods=["POST"])
def start_sip():
    if "user" not in session:
        return jsonify({"error": "Login required"}), 401

    data = request.json
    coin = data["coin"]
    amount = int(data["amount"])
    months = int(data["months"])

    user = users_col.find_one({"email": session["user"]})
    wallet = user["wallet"]

    total = amount * months

    if wallet["cash"] < total:
        return jsonify({"error": "Insufficient balance"})

    # 💰 wallet minus
    wallet["cash"] -= total

    users_col.update_one(
        {"email": session["user"]},
        {"$set": {"wallet": wallet}}
    )

    # ✅ FIXED SIP DOC
    sip_id = sip_col.insert_one({
        "email": session["user"],
        "coin": coin,
        "amount": amount,
        "months": months,
        "total": total,

        # 🔐 REQUIRED FIELDS
        "total_invested": 0,
        "units": 0,
        "executed_months": 0,

        "status": "ACTIVE",
        "created_at": datetime.now()
    }).inserted_id

    return jsonify({
        "id": str(sip_id),
        "coin": coin,
        "amount": amount,
        "wallet_cash": wallet["cash"]
    })



@app.route("/sip/close/<sip_id>", methods=["POST"])
def close_sip(sip_id):
    if "user" not in session:
        return jsonify({"error": "Login required"}), 401

    sip = sip_col.find_one({"_id": ObjectId(sip_id)})
    if not sip:
        return jsonify({"error": "Invalid SIP"})

    user = users_col.find_one({"email": session["user"]})
    wallet = user["wallet"]

    # 💰 refund full SIP amount
    wallet["cash"] += sip["total"]

    users_col.update_one(
        {"email": session["user"]},
        {"$set": {"wallet": wallet}}
    )

    sip_col.delete_one({"_id": ObjectId(sip_id)})

    return jsonify({
        "wallet_cash": wallet["cash"]
    })



def sip_executor():
    while True:
        time.sleep(10)
        now = datetime.now()

        for sip in sip_col.find({"status": "ACTIVE"}):
            executed = sip.get("executed_months", 0)
            months = sip.get("months", 0)

            if executed >= months:
                sip_col.update_one(
                    {"_id": sip["_id"]},
                    {"$set": {"status": "COMPLETED"}}
                )
                continue

            last_exec = sip.get("last_executed_at")
            if last_exec:
                if (now - last_exec).total_seconds() < 10:
                    continue

            user = users_col.find_one({"email": sip["email"]})
            if not user:
                continue

            if user["wallet"]["cash"] < sip["amount"]:
                continue

            base = random.randint(2000, 5000)
            movement = random.uniform(-0.2, 0.2)
            price = round(base * (1 + movement), 2)

            qty = sip["amount"] / price
            coin = sip["coin"]

            # ✅ SAFE SIP WALLET UPDATE
            users_col.update_one(
                {"email": sip["email"]},
                {
                    "$inc": {
                        "wallet.cash": -sip["amount"],
                        f"wallet.coins.{coin}": qty
                    }
                }
            )

            sip_col.update_one(
                {"_id": sip["_id"]},
                {
                    "$set": {
                        "executed_months": executed + 1,
                        "total_invested": sip.get("total_invested", 0) + sip["amount"],
                        "units": sip.get("units", 0) + qty,
                        "last_executed_at": now
                    }
                }
            )



@app.route("/api/wallet")
def api_wallet():
    if "user" not in session:
        return jsonify({"error": "Login required"}), 401

    user = users_col.find_one({"email": session["user"]})
    return jsonify({
        "cash": user["wallet"]["cash"]
    })


@app.route("/send_crypto", methods=["POST"])
def send_crypto():
    if "user" not in session:
        return redirect(url_for("login"))

    sender_email = session["user"]
    receiver_email = request.form["receiver"].strip()
    rupees = float(request.form.get("rupees", 0))

    # ❌ self transfer not allowed
    if sender_email == receiver_email:
        return "You cannot send money to yourself"

    if rupees <= 0:
        return "Invalid amount"

    sender = users_col.find_one({"email": sender_email})
    receiver = users_col.find_one({"email": receiver_email})

    if not receiver:
        return "Receiver not found"

    # ❌ insufficient balance
    if sender["wallet"]["cash"] < rupees:
        return "Insufficient balance"

    # 🔻 SENDER → money minus
    users_col.update_one(
        {"email": sender_email},
        {
            "$inc": {
                "wallet.cash": -rupees
            }
        }
    )

    # 🔺 RECEIVER → money plus
    users_col.update_one(
        {"email": receiver_email},
        {
            "$inc": {
                "wallet.cash": rupees
            }
        }
    )

    # 🧾 SAVE TRANSFER HISTORY
    transfers_col.insert_one({
        "sender": sender_email,
        "receiver": receiver_email,
        "amount": rupees,
        "type": "CASH_TRANSFER",
        "created_at": datetime.now()
    })

    return redirect(url_for("profile"))


# ================= SIP PAGE =================
@app.route("/sip_page")
def sip_page():
    if "user" not in session:
        return redirect(url_for("login"))

    user = users_col.find_one({"email": session["user"]})

    sip_list = list(sip_col.find({
        "email": session["user"],
        "status": "ACTIVE"
    }))

    return render_template(
        "sip_page.html",
        sip_list=sip_list,
        wallet=user["wallet"],
        coins=COINS,
        user=session["user"]
    )


# ================= LOGOUT =================
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


print("MongoDB connected successfully")


if __name__ == "__main__":
    threading.Thread(target=stoploss_watcher, daemon=True).start()
    threading.Thread(target=sip_executor, daemon=True).start()
    app.run(debug=False)
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)



