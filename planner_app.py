"""Local Flask dashboard. Start the supplied simulator before running this file."""

import hmac
import os
import secrets
import threading
import time
from urllib.error import HTTPError, URLError

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for

from planner_inbox import load_env
from planner_service import Planner, watch_factory


def create_app(planner=None, live=False):
    load_env()
    app = Flask(__name__)
    app.secret_key = secrets.token_bytes(32)
    app.config.update(SESSION_COOKIE_NAME="kenari_planner", SESSION_COOKIE_SAMESITE="Strict")
    planner = planner or Planner()
    token = secrets.token_urlsafe(32)
    password = os.getenv("PLANNER_PASSWORD", "")
    wake = threading.Event()
    status = {"error": None}
    failed_logins = []
    login_lock = threading.Lock()

    def worker():
        while True:
            wake.wait(3)
            wake.clear()
            try:
                planner.refresh()
                status["error"] = None
            except (OSError, ValueError) as error:
                status["error"] = ("Could not reach the simulator. Start app/server.py on port 8090."
                                   if isinstance(error, OSError) else str(error))

    if live:
        planner.enable_background_ai()
        threading.Thread(target=worker, daemon=True).start()
        threading.Thread(target=watch_factory, args=(planner, wake), daemon=True).start()
        wake.set()

    @app.before_request
    def authorize():
        if request.host.split(":")[0] not in {"localhost", "127.0.0.1"}:
            abort(400)
        if request.endpoint in {"login", "static"}:
            return
        if password and not session.get("planner_token"):
            if request.path.startswith("/api/"):
                return jsonify(error="Sign in to continue."), 401
            return redirect(url_for("login"))
        if request.method == "POST":
            expected_token = session.get("planner_token", token)
            submitted_token = request.form.get("token", "") if request.endpoint == "logout" else request.headers.get("X-Planner-Token", "")
            if not hmac.compare_digest(submitted_token.encode(), expected_token.encode()):
                abort(403)

    @app.after_request
    def response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if not password or session.get("planner_token"):
            return redirect(url_for("dashboard"))
        if request.method == "GET":
            session.setdefault("login_token", secrets.token_urlsafe(24))
            return render_template("login.html", token=session["login_token"])
        login_token = session.get("login_token")
        if not login_token or not hmac.compare_digest(request.form.get("token", "").encode(), login_token.encode()):
            abort(403)
        with login_lock:
            now = time.monotonic()
            failed_logins[:] = [attempt for attempt in failed_logins if now - attempt < 60]
            if len(failed_logins) >= 5:
                return render_template("login.html", token=login_token,
                                       error="Too many attempts. Wait a minute and try again."), 429
            valid_password = hmac.compare_digest(request.form.get("password", "").encode(), password.encode())
            if request.form.get("username", "").strip() != "planner" or not valid_password:
                failed_logins.append(now)
                return render_template("login.html", token=login_token,
                                       error="The username or password is incorrect."), 401
            failed_logins.clear()
        session.clear()
        session["planner_token"] = secrets.token_urlsafe(32)
        return redirect(url_for("dashboard"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    def dashboard():
        return render_template("planner.html", token=session.get("planner_token", token), sign_in=bool(password),
                               practice=os.getenv("PLANNER_PRACTICE", "1") == "1")

    @app.get("/api/snapshot")
    def snapshot():
        if not live:
            planner.refresh()
        if status["error"]:
            return jsonify(error=status["error"]), 503
        if planner.snapshot is None:
            return jsonify(error="Loading factory briefing…"), 503
        return jsonify(planner.snapshot)

    @app.post("/api/submit")
    def submit():
        body = request.get_json()
        result = planner.commit(body.get("draft_id"), body.get("consent") is True)
        wake.set()
        return jsonify(result)

    @app.post("/api/review")
    def review():
        body = request.get_json()
        planner.review(body.get("id"), body.get("accept_model") is True, body.get("draft_id"))
        return jsonify(ok=True)

    @app.post("/api/practice")
    def practice_action():
        if os.getenv("PLANNER_PRACTICE", "1") != "1":
            abort(403)
        body = request.get_json()
        with planner.lock:
            if body.get("action") == "reset":
                scenario = body.get("scenario")
                if scenario not in {"practice1.json", "practice2.json", "custom_demo.json"}:
                    raise ValueError("Choose a practice scenario from the menu.")
                planner.factory("/reset", {"scenario": scenario})
                planner.clear()
            elif body.get("action") == "delay":
                snapshot = planner.refresh()
                po = next(iter(snapshot["briefing"]["purchase_orders"]), None)
                if not po:
                    raise ValueError("There are no open purchase orders to delay.")
                day = max(snapshot["briefing"]["day"], po["promised_arrival"])
                name = "Pacific Asia" if po["supplier"] == "PACIFIC-ASIA" else "KL Trade"
                planner.factory("/inject", {
                    "type": "supplier_delay", "supplier": po["supplier"], "arr_from": day, "arr_to": day + 1,
                    "delay_days": 3, "message": {"text": f"{name}: deliveries for Day {day}-{day + 1} pushed 3 days.",
                                                 "from": "Purchasing inbox", "channel": "Email"},
                })
            elif body.get("action") == "breakdown":
                snapshot = planner.refresh()
                day = snapshot["briefing"]["day"]
                if not snapshot["plan"]:
                    raise ValueError("Reset the scenario before injecting a breakdown.")
                planner.factory("/inject", {
                    "type": "breakdown", "station": "S2", "loss": {day: 480},
                    "message": {"text": "S2 reflow oven fault. Line stopped today. Back tomorrow.",
                                "from": "Maintenance", "channel": "Email"},
                })
            else:
                raise ValueError("Unknown practice action.")
            planner.refresh()
        wake.set()
        return jsonify(ok=True)

    @app.errorhandler(ValueError)
    def invalid(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(HTTPError)
    def factory_rejected(error):
        return jsonify(error=f"The simulator rejected the request (HTTP {error.code}). Refresh and try again."), 409

    @app.errorhandler(URLError)
    def factory_unavailable(error):
        return jsonify(error="Could not reach the simulator. Check that it is running on port 8090."), 503

    return app


if __name__ == "__main__":
    load_env()
    if not os.getenv("PLANNER_PASSWORD"):
        os.environ["PLANNER_PASSWORD"] = secrets.token_urlsafe(14)
        print(f'Planner login — username: planner | startup password: {os.environ["PLANNER_PASSWORD"]}', flush=True)
    else:
        print("Planner login — username: planner | password from PLANNER_PASSWORD", flush=True)
    create_app(live=True).run(host="127.0.0.1", port=int(os.getenv("PLANNER_PORT", "8091")), threaded=True)
