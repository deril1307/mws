from flask import jsonify


def json_success(message=None, status_code=200, **payload):
    """Build a consistent JSON success response."""
    body = {"success": True, **payload}
    if message is not None:
        body["message"] = message
    return jsonify(body), status_code


def json_error(error, status_code=400, **payload):
    """Build a consistent JSON error response."""
    body = {"success": False, "error": error, **payload}
    return jsonify(body), status_code
