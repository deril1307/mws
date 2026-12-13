# type: ignore
from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from extensions import limiter
from models import Customer, User

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("20 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.dashboard"))

    if request.method == "POST":
        nik = request.form.get("nik")
        password = request.form.get("password")
        if not nik or not password:
            return jsonify(success=False, message="NIK dan password wajib diisi!"), 400

        user = User.query.filter_by(nik=nik).first()
        if user and user.check_password(password):
            login_user(user)
            if user.role == "mechanic":
                session["show_new_task_popup"] = True
            return jsonify(success=True, redirect_url=url_for("dashboard.dashboard"))
        return jsonify(success=False, message="NIK atau password salah!"), 401

    return render_template("auth/login.html")


@auth_bp.route("/login-customer", methods=["GET", "POST"])
@limiter.limit("20 per minute", methods=["POST"])
def login_customer():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        customer = Customer.query.filter_by(username=username).first()

        if customer and customer.check_password(password):
            login_user(customer)
            return jsonify({"success": True, "redirect_url": url_for("dashboard.customer_dashboard")})
        return jsonify({"success": False, "message": "Username atau password salah."}), 401

    if current_user.is_authenticated and isinstance(current_user, Customer):
        return redirect(url_for("dashboard.customer_dashboard"))

    return render_template("auth/login_customer.html")


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("main.home"))
