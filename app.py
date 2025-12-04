# app.py
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import utils
import os

app = Flask(__name__, static_folder="static", static_url_path="/static")
CORS(app)

# adjust if your data files have different names/paths
DATA_FILES = [
    os.path.join("data", "Sales", "Sales 2014.csv"),
    os.path.join("data", "Sales", "sales 2015.csv"),
    os.path.join("data", "Sales", "sales 2016.csv"),
    os.path.join("data", "Sales", "sales 2017.csv"),
]

# Load data once at startup (cached)
print("Loading CSV files...")
df_all = utils.load_and_prepare(DATA_FILES)
print(f"Loaded {len(df_all)} rows across files")

@app.route("/")
def index():
    return send_from_directory("static", "index.html")

@app.route("/api/meta")
def api_meta():
    """Return available filter values and basic metadata"""
    meta = utils.get_metadata(df_all)
    return jsonify(meta)

@app.route("/api/aggregate")
def api_aggregate():
    """
    Main endpoint that accepts query params and returns all chart payloads in one JSON response.
    Query params:
      years (comma-separated), regions, categories, channels, start_date, end_date, top_n
    """
    params = {
        "years": request.args.get("years"),
        "regions": request.args.get("regions"),
        "categories": request.args.get("categories"),
        "channels": request.args.get("channels"),
        "start_date": request.args.get("start_date"),
        "end_date": request.args.get("end_date"),
        "top_n": int(request.args.get("top_n")) if request.args.get("top_n") else 10,
    }
    # filter
    df_filtered = utils.filter_df(df_all, params)
    # compute payload for multi graphs
    payload = utils.build_dashboard_payload(df_filtered, top_n=params["top_n"])
    # include count
    payload["row_count"] = len(df_filtered)
    return jsonify(payload)

if __name__ == "__main__":
    app.run(debug=True, port=5000)
