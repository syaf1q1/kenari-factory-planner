"""Local Flask dashboard. Start the supplied simulator before running this file."""

import hmac
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError

from flask import Flask, abort, g, jsonify, redirect, render_template, request, send_from_directory, session, url_for

from planner_inbox import load_env
from planner_service import Planner, watch_factory

NUXT_BUILD = Path(__file__).resolve().parent.parent / "frontend" / ".output" / "public"
LOGIN_SETTINGS = {"user": "USER_PASSWORD", "planner": "PLANNER_PASSWORD"}
# Optional long secret codes that sign in an account without its password (sign-in page or scripts).
TOKEN_SETTINGS = {"user": "USER_ACCESS_TOKEN", "planner": "PLANNER_ACCESS_TOKEN"}
MIN_TOKEN_LENGTH = 32


def access_tokens():
    """Accounts whose access token is set and long enough. Short or blank tokens stay switched off."""
    tokens = {}
    for username, setting in TOKEN_SETTINGS.items():
        value = os.getenv(setting, "").strip()
        if len(value) >= MIN_TOKEN_LENGTH:
            tokens[username] = value
    if len(set(tokens.values())) < len(tokens):
        raise RuntimeError("USER_ACCESS_TOKEN and PLANNER_ACCESS_TOKEN must be different.")
    return tokens


def create_app(planner=None, live=False):
    load_env()
    app = Flask(__name__)
    app.secret_key = secrets.token_bytes(32)
    app.config.update(SESSION_COOKIE_NAME="kenari_planner", SESSION_COOKIE_SAMESITE="Strict")
    planner = planner or Planner()
    passwords = {username: os.getenv(setting) or secrets.token_urlsafe(14)
                 for username, setting in LOGIN_SETTINGS.items()}
    tokens = access_tokens()
    wake = threading.Event()
    status = {"error": None}
    failed_logins = []
    login_lock = threading.Lock()

    def too_many_failures():
        now = time.monotonic()
        failed_logins[:] = [attempt for attempt in failed_logins if now - attempt < 60]
        return len(failed_logins) >= 5

    def account_for_token(value):
        """Compare against every account in constant time so the answer does not leak which one matched."""
        match = None
        for username, token in tokens.items():
            if hmac.compare_digest(value.encode(), token.encode()):
                match = username
        return match

    def worker():
        while True:
            wake.wait(3)
            wake.clear()
            try:
                planner.refresh()
                status["error"] = None
            except (OSError, ValueError) as error:
                status["error"] = ("Could not reach the simulator. Start simulator/app/server.py on port 8090."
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
        bearer = request.headers.get("Authorization", "")
        if bearer:
            # Scripts sign in with their access token on each call. No cookie is used, so no form token is needed.
            if not request.path.startswith("/api/") or not bearer.startswith("Bearer "):
                return jsonify(error="Use Authorization: Bearer <access token> with /api/ addresses."), 401
            with login_lock:
                if too_many_failures():
                    return jsonify(error="Too many attempts. Wait a minute and try again."), 429
                username = account_for_token(bearer[len("Bearer "):].strip())
                if not username:
                    failed_logins.append(time.monotonic())
                    return jsonify(error="The access token is not valid."), 401
            g.username, g.via_token = username, True
            if request.method == "POST" and username != "planner":
                return jsonify(error="This account can view plans. A planner account is required to make changes."), 403
            return
        g.via_token = False
        if session.get("username") not in passwords or not session.get("planner_token"):
            if request.path.startswith("/api/"):
                return jsonify(error="Sign in to continue."), 401
            return redirect(url_for("login"))
        g.username = session["username"]
        if request.method == "POST":
            if request.endpoint != "logout" and session["username"] != "planner":
                return jsonify(error="This account can view plans. A planner account is required to make changes."), 403
            expected_token = session["planner_token"]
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
        if session.get("username") in passwords and session.get("planner_token"):
            return redirect(url_for("workspace"))
        if request.method == "GET":
            session.setdefault("login_token", secrets.token_urlsafe(24))
            return render_template("login.html", token=session["login_token"], username="planner",
                                   token_sign_in=bool(tokens))
        login_token = session.get("login_token")
        if not login_token or not hmac.compare_digest(request.form.get("token", "").encode(), login_token.encode()):
            abort(403)
        username = request.form.get("username", "").strip()
        access_token = request.form.get("access_token", "").strip()
        page = dict(token=login_token, username=username, token_sign_in=bool(tokens))
        with login_lock:
            if too_many_failures():
                return render_template("login.html", error="Too many attempts. Wait a minute and try again.",
                                       **page), 429
            if access_token:
                username = account_for_token(access_token)
                if not username:
                    failed_logins.append(time.monotonic())
                    return render_template("login.html", error="The access token is not valid.",
                                           method="token", **page), 401
            else:
                valid_password = hmac.compare_digest(request.form.get("password", "").encode(),
                                                      passwords.get(username, "").encode())
                if username not in passwords or not valid_password:
                    failed_logins.append(time.monotonic())
                    return render_template("login.html", error="The username or password is incorrect.",
                                           **page), 401
            failed_logins.clear()
        session.clear()
        session["username"] = username
        session["planner_token"] = secrets.token_urlsafe(32)
        return redirect(url_for("workspace"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    def dashboard():
        return redirect(url_for("workspace"))

    @app.get("/workspace/")
    def workspace():
        if not (NUXT_BUILD / "index.html").is_file():
            return "Build the Nuxt dashboard from the frontend folder with npm.cmd ci and npm.cmd run build.", 503
        return send_from_directory(NUXT_BUILD, "index.html")

    @app.get("/workspace/_nuxt/<path:asset>")
    def workspace_asset(asset):
        return send_from_directory(NUXT_BUILD / "_nuxt", asset)

    @app.get("/api/workspace")
    def workspace_config():
        can_edit = g.username == "planner"
        return jsonify(username=g.username, role="planner" if can_edit else "user",
                       token=None if g.via_token else session["planner_token"], can_edit=can_edit,
                       practice=can_edit and os.getenv("PLANNER_PRACTICE", "1") == "1")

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
    for account, setting in LOGIN_SETTINGS.items():
        if not os.getenv(setting):
            os.environ[setting] = secrets.token_urlsafe(14)
            print(f"Username: {account} | startup password: {os.environ[setting]}", flush=True)
        else:
            print(f"Username: {account} | password from {setting}", flush=True)
    enabled = access_tokens()
    for account, setting in TOKEN_SETTINGS.items():
        state = "on" if account in enabled else f"off (set {setting} to {MIN_TOKEN_LENGTH}+ characters to turn it on)"
        print(f"Username: {account} | access token sign-in {state}", flush=True)
    create_app(live=True).run(host="127.0.0.1", port=int(os.getenv("PLANNER_PORT", "8091")), threaded=True)
