"""
Utility auth blueprint (optional secondary login helper).

NOTE: The primary login endpoint is in auth.py (auth_bp, POST /auth/login).
This module is kept for reference but is NOT registered as a blueprint to
avoid duplicate /auth/login conflicts. Import functions from here if needed.
"""
from flask import request, jsonify, current_app
from flask_jwt_extended import create_access_token
from models import User


def build_auth_token_response(email: str, password: str):
    """Shared login logic — returns a JSON response tuple."""
    user = User.query.filter_by(email=email).first()
    if user and user.check_password(password):
        additional_claims = {"role": user.role}
        access_token = create_access_token(
            identity=str(user.id),
            additional_claims=additional_claims,
        )
        return jsonify({
            "access_token": access_token,
            "token": access_token,
            "user": {"id": user.id, "name": user.name, "email": user.email, "role": user.role},
        }), 200
    return jsonify({"error": "Invalid credentials"}), 401
