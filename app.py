import os
import re
import uuid
import time
import socket
import ipaddress
import threading
from pathlib import Path
from urllib.parse import urlparse, unquote

import requests
from flask import Flask, request, jsonify, send_file, make_response
from werkzeug.utils import secure_filename

app = Flask(__name__)

# ---------------- CONFIGURATION ----------------

BASE_DIR = Path(os.getenv("TEMP_DIR", "/tmp/media-platform"))
BASE_DIR.mkdir(parents=True, exist_ok=True)

MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "500"))
MAX_FILE_SIZE = MAX_FILE_MB * 1024 * 1024
MAX_REDIRECTS = 5

# Example: example.com,cdn.example.com
ALLOWED_HOSTS = {
    item.strip().lower()
    for item in os.getenv("ALLOWED_HOSTS", "").split(",")
    if item.strip()
}

jobs = {}
jobs_lock = threading.Lock()

# ---------------- CORS ----------------

@app.after_request
def add_cors(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = (
        "GET, POST, OPTIONS"
    )
    response.headers["Access-Control-Allow-Headers"] = (
        "Content-Type"
    )
    response.headers["Access-Control-Expose-Headers"] = (
        "Content-Disposition, Content-Length"
    )
    return response


@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "service": "Media Platform Backend",
        "status": "online",
        "version": "1.0"
    })


# ---------------- URL SECURITY ----------------

def validate_url(url):
    if not url or len(url) > 4096:
        raise ValueError("Invalid URL")

    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https"):
        raise ValueError("Only HTTP and HTTPS links are supported")

    if not parsed.hostname:
        raise ValueError("Invalid hostname")

    if parsed.username or parsed.password:
        raise ValueError("Login-based URLs are not supported")

    host = parsed.hostname.lower()

    if not ALLOWED_HOSTS:
        raise ValueError("Backend ALLOWED_HOSTS is not configured")

    allowed = any(
        host == domain or host.endswith("." + domain)
        for domain in ALLOWED_HOSTS
    )

    if not allowed:
        raise ValueError("This source domain is not approved")

    try:
        addresses = socket.getaddrinfo(
            host, None, type=socket.SOCK_STREAM
        )

        if not addresses:
            raise ValueError("Host could not be resolved")

        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])

            if not ip.is_global:
                raise ValueError("Private or local network URLs are blocked")

    except socket.gaierror:
        raise ValueError("Could not resolve source hostname")

    return url


def safe_request(url, method="GET", stream=False, headers=None):
    current_url = url

    for _ in range(MAX_REDIRECTS + 1):
        validate_url(current_url)

        response = requests.request(
            method,
            current_url,
            headers=headers or {},
            stream=stream,
            timeout=(15, 60),
            allow_redirects=False,
            verify=True
        )

        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            response.close()

            if not location:
                raise ValueError("Invalid redirect")

            from urllib.parse import urljoin
            current_url = urljoin(current_url, location)
            continue

        return response, current_url

    raise ValueError("Too many redirects")


def get_filename(url):
    name = unquote(urlparse(url).path.split("/")[-1])
    name = secure_filename(name)

    if not name:
        name = "media-download"

    return name


# ---------------- MEDIA INFORMATION ----------------

@app.route("/info", methods=["GET"])
def info():
    url = request.args.get("url", "").strip()

    try:
        validate_url(url)

        response, final_url = safe_request(
            url,
            method="HEAD"
        )

        if response.status_code >= 400 or response.status_code == 405:
            response.close()
            response, final_url = safe_request(
                url,
                method="GET",
                headers={"Range": "bytes=0-0"}
            )

        if response.status_code >= 400:
            response.close()
            return jsonify({
                "error": "Could not read media information"
            }), 400

        content_type = response.headers.get(
            "Content-Type", ""
        ).lower()

        content_length = response.headers.get("Content-Length")

        if response.status_code == 206:
            content_range = response.headers.get("Content-Range", "")
            match = re.search(r"/(\d+)$", content_range)

            if match:
                content_length = match.group(1)

        response.close()

        size = int(content_length) if content_length and content_length.isdigit() else 0

        if size > MAX_FILE_SIZE:
            return jsonify({
                "error": f"File exceeds {MAX_FILE_MB} MB limit"
            }), 413

        if content_type and not (
            content_type.startswith("video/")
            or content_type.startswith("audio/")
            or content_type.startswith("image/")
            or content_type == "application/octet-stream"
        ):
            return jsonify({
                "error": "This link does not appear to be a media file"
            }), 400

        filename = get_filename(final_url)

        return jsonify({
            "title": filename,
            "thumb": None,
            "duration": None,
            "uploader": urlparse(final_url).hostname,
            "description": "Direct media file",
            "options": [{
                "label": "Original file",
                "h": 0,
                "size": size
            }]
        })

    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------- DOWNLOAD WORKER ----------------

def download_worker(job_id, url):
    job = jobs[job_id]

    temp_path = BASE_DIR / f"{job_id}.part"
    final_path = BASE_DIR / f"{job_id}.media"

    try:
        job["status"] = "preparing"

        response, final_url = safe_request(
            url,
            method="GET",
            stream=True
        )

        if response.status_code != 200:
            response.close()
            raise ValueError(
                f"Source returned HTTP {response.status_code}"
            )

        total = int(response.headers.get("Content-Length", 0))

        if total > MAX_FILE_SIZE:
            response.close()
            raise ValueError(
                f"File exceeds {MAX_FILE_MB} MB limit"
            )

        job["total"] = total
        job["status"] = "downloading"

        downloaded = 0

        with open(temp_path, "wb") as output:
            for chunk in response.iter_content(chunk_size=256 * 1024):
                if job["cancel"].is_set():
                    raise InterruptedError("Download cancelled")

                if not chunk:
                    continue

                downloaded += len(chunk)

                if downloaded > MAX_FILE_SIZE:
                    raise ValueError("File size limit exceeded")

                output.write(chunk)
                job["done"] = downloaded

        response.close()

        if job["cancel"].is_set():
            raise InterruptedError("Download cancelled")

        temp_path.replace(final_path)

        job["path"] = str(final_path)
        job["filename"] = get_filename(final_url)
        job["size"] = downloaded
        job["status"] = "ready"

    except InterruptedError:
        job["status"] = "cancelled"

    except Exception as exc:
        job["status"] = "error"
        job["error"] = str(exc)

    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


# ---------------- START DOWNLOAD ----------------

@app.route("/start", methods=["GET"])
def start():
    url = request.args.get("url", "").strip()

    try:
        validate_url(url)

        job_id = uuid.uuid4().hex

        job = {
            "status": "preparing",
            "done": 0,
            "total": 0,
            "size": 0,
            "path": None,
            "filename": None,
            "error": None,
            "cancel": threading.Event(),
            "created": time.time()
        }

        with jobs_lock:
            jobs[job_id] = job

        thread = threading.Thread(
            target=download_worker,
            args=(job_id, url),
            daemon=True
        )
        thread.start()

        return jsonify({
            "id": job_id,
            "status": "preparing"
        })

    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------- DOWNLOAD STATUS ----------------

@app.route("/status/<job_id>", methods=["GET"])
def status(job_id):
    job = jobs.get(job_id)

    if not job:
        return jsonify({"error": "Job not found"}), 404

    return jsonify({
        "status": job["status"],
        "done": job["done"],
        "total": job["total"],
        "size": job["size"],
        "error": job["error"]
    })


# ---------------- GET COMPLETED FILE ----------------

@app.route("/file/<job_id>", methods=["GET"])
def file(job_id):
    job = jobs.get(job_id)

    if not job:
        return jsonify({"error": "Job not found"}), 404

    if job["status"] != "ready":
        return jsonify({
            "error": "File is not ready"
        }), 409

    path = Path(job["path"])

    if not path.exists():
        return jsonify({
            "error": "File has expired or is unavailable"
        }), 404

    return send_file(
        path,
        as_attachment=True,
        download_name=job["filename"] or "media-download",
        conditional=True
    )


# ---------------- CANCEL DOWNLOAD ----------------

@app.route("/cancel/<job_id>", methods=["GET", "POST"])
def cancel(job_id):
    job = jobs.get(job_id)

    if not job:
        return jsonify({"error": "Job not found"}), 404

    if job["status"] in ("ready", "error", "cancelled"):
        return jsonify({
            "status": job["status"]
        })

    job["cancel"].set()

    return jsonify({
        "status": "cancelling"
    })


# ---------------- HEALTH CHECK ----------------

@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "healthy",
        "service": "media-platform"
    })


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False
)
