"""
SimpleHTTP - A Multithreaded HTTP/1.1 Server Built from Raw Sockets
====================================================================
Author:  Adan (CSCI Networks Course Project)
Date:    Spring 2026

This server implements HTTP/1.1 from scratch using Python's socket library.
No high-level HTTP libraries (http.server, flask, etc.) are used.

Features:
  - GET:  Serve static files (HTML, CSS, JS, images) with proper MIME types
  - POST: Accept form data and file uploads
  - Multithreaded: Handle multiple simultaneous client connections
  - Logging: Access log with timestamps, IPs, methods, status codes
  - Directory listing: Auto-generated index when no index.html exists
  - Error pages: Custom 404, 403, 500 HTML responses
  - Keep-Alive: Persistent connections per HTTP/1.1 spec
"""

import socket
import threading
import os
import sys
import time
import logging
import mimetypes
import urllib.parse
from datetime import datetime, timezone

# ----------------------------------------------
#  Configuration
# ----------------------------------------------

HOST = "0.0.0.0"          # Listen on all interfaces
PORT = 8080               # Default port (change via command line)
WEB_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "www")
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
BUFFER_SIZE = 4096         # Bytes to read at a time from socket
KEEP_ALIVE_TIMEOUT = 15    # Seconds to keep connection open
MAX_REQUEST_SIZE = 10 * 1024 * 1024  # 10 MB max request body

# ----------------------------------------------
#  Logging Setup
# ----------------------------------------------

os.makedirs(LOG_DIR, exist_ok=True)

# Access log - records every HTTP request (like Apache/Nginx access.log)
access_logger = logging.getLogger("access")
access_logger.setLevel(logging.INFO)
access_handler = logging.FileHandler(os.path.join(LOG_DIR, "access.log"))
access_handler.setFormatter(logging.Formatter("%(message)s"))
access_logger.addHandler(access_handler)

# Console handler for live monitoring
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(logging.Formatter("%(message)s"))
access_logger.addHandler(console_handler)

# Error log - records server errors and exceptions
error_logger = logging.getLogger("error")
error_logger.setLevel(logging.ERROR)
error_handler = logging.FileHandler(os.path.join(LOG_DIR, "error.log"))
error_handler.setFormatter(logging.Formatter("%(asctime)s - %(message)s"))
error_logger.addHandler(error_handler)

# ----------------------------------------------
#  MIME Type Detection
# ----------------------------------------------

# Extend Python's built-in MIME types with common web types
EXTRA_MIME_TYPES = {
    ".html": "text/html",
    ".htm":  "text/html",
    ".css":  "text/css",
    ".js":   "application/javascript",
    ".json": "application/json",
    ".png":  "image/png",
    ".jpg":  "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif":  "image/gif",
    ".svg":  "image/svg+xml",
    ".ico":  "image/x-icon",
    ".txt":  "text/plain",
    ".pdf":  "application/pdf",
    ".xml":  "application/xml",
    ".webp": "image/webp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".mp4":  "video/mp4",
}

def get_mime_type(filepath):
    """Determine MIME type from file extension."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext in EXTRA_MIME_TYPES:
        return EXTRA_MIME_TYPES[ext]
    mime, _ = mimetypes.guess_type(filepath)
    return mime or "application/octet-stream"

# ----------------------------------------------
#  HTTP Request Parser
# ----------------------------------------------

class HTTPRequest:
    """
    Parses a raw HTTP request into structured components.

    An HTTP request looks like:
        GET /index.html HTTP/1.1\r\n
        Host: localhost:8080\r\n
        Connection: keep-alive\r\n
        \r\n
        [optional body for POST]
    """

    def __init__(self, raw_data):
        self.method = ""
        self.path = ""
        self.version = ""
        self.headers = {}
        self.body = b""
        self.query_params = {}
        self.valid = False

        self._parse(raw_data)

    def _parse(self, raw_data):
        """Parse raw bytes into HTTP request components."""
        try:
            # Split headers from body at the blank line (\r\n\r\n)
            if b"\r\n\r\n" not in raw_data:
                return

            header_section, self.body = raw_data.split(b"\r\n\r\n", 1)
            header_lines = header_section.decode("utf-8").split("\r\n")

            # Parse the request line: "GET /path HTTP/1.1"
            request_line = header_lines[0].split(" ")
            if len(request_line) < 3:
                return

            self.method = request_line[0].upper()
            raw_path = request_line[1]
            self.version = request_line[2]

            # Separate path from query string: /search?q=hello -> path=/search, q=hello
            if "?" in raw_path:
                self.path, query_string = raw_path.split("?", 1)
                self.query_params = urllib.parse.parse_qs(query_string)
            else:
                self.path = raw_path

            # URL-decode the path (e.g., %20 -> space)
            self.path = urllib.parse.unquote(self.path)

            # Parse headers into a dictionary
            for line in header_lines[1:]:
                if ": " in line:
                    key, value = line.split(": ", 1)
                    self.headers[key.lower()] = value

            self.valid = True

        except Exception:
            self.valid = False

    def content_length(self):
        """Return Content-Length header value, or 0 if not present."""
        return int(self.headers.get("content-length", 0))

    def wants_keep_alive(self):
        """Check if client wants persistent connection (default in HTTP/1.1)."""
        conn = self.headers.get("connection", "").lower()
        if self.version == "HTTP/1.1":
            return conn != "close"
        return conn == "keep-alive"

# ----------------------------------------------
#  HTTP Response Builder
# ----------------------------------------------

class HTTPResponse:
    """
    Builds a properly formatted HTTP response.

    An HTTP response looks like:
        HTTP/1.1 200 OK\r\n
        Content-Type: text/html\r\n
        Content-Length: 1234\r\n
        \r\n
        <html>...</html>
    """

    STATUS_MESSAGES = {
        200: "OK",
        201: "Created",
        301: "Moved Permanently",
        304: "Not Modified",
        400: "Bad Request",
        403: "Forbidden",
        404: "Not Found",
        405: "Method Not Allowed",
        413: "Payload Too Large",
        500: "Internal Server Error",
    }

    def __init__(self, status_code=200):
        self.status_code = status_code
        self.headers = {}
        self.body = b""

        # Default headers
        self.headers["Server"] = "SimpleHTTP/1.0 (Python)"
        self.headers["Date"] = datetime.now(timezone.utc).strftime(
            "%a, %d %b %Y %H:%M:%S GMT"
        )

    def set_body(self, content, content_type="text/html"):
        """Set response body and automatically set Content-Type and Content-Length."""
        if isinstance(content, str):
            self.body = content.encode("utf-8")
        else:
            self.body = content
        self.headers["Content-Type"] = content_type
        self.headers["Content-Length"] = str(len(self.body))

    def set_keep_alive(self, keep_alive):
        """Set Connection header based on keep-alive preference."""
        if keep_alive:
            self.headers["Connection"] = "keep-alive"
            self.headers["Keep-Alive"] = f"timeout={KEEP_ALIVE_TIMEOUT}"
        else:
            self.headers["Connection"] = "close"

    def build(self):
        """Serialize the response into bytes ready to send over the socket."""
        status_msg = self.STATUS_MESSAGES.get(self.status_code, "Unknown")

        # Status line
        response = f"HTTP/1.1 {self.status_code} {status_msg}\r\n"

        # Headers
        for key, value in self.headers.items():
            response += f"{key}: {value}\r\n"

        # Blank line separates headers from body
        response += "\r\n"

        return response.encode("utf-8") + self.body

# ----------------------------------------------
#  Error Page Generator
# ----------------------------------------------

def error_page(code, message, detail=""):
    """Generate a styled HTML error page."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{code} {message}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            display: flex; justify-content: center; align-items: center;
            min-height: 100vh; margin: 0;
            background: #f5f5f5; color: #333;
        }}
        .error-box {{
            text-align: center; padding: 3rem;
            background: white; border-radius: 12px;
            box-shadow: 0 2px 12px rgba(0,0,0,0.08);
            max-width: 500px;
        }}
        .code {{ font-size: 4rem; font-weight: 700; color: #e74c3c; margin: 0; }}
        .message {{ font-size: 1.3rem; color: #555; margin: 0.5rem 0; }}
        .detail {{ font-size: 0.9rem; color: #888; margin-top: 1rem; }}
        a {{ color: #3498db; text-decoration: none; }}
        a:hover {{ text-decoration: underline; }}
    </style>
</head>
<body>
    <div class="error-box">
        <p class="code">{code}</p>
        <p class="message">{message}</p>
        {f'<p class="detail">{detail}</p>' if detail else ''}
        <p style="margin-top: 1.5rem;"><a href="/">Back to Home</a></p>
    </div>
</body>
</html>"""

# ----------------------------------------------
#  Directory Listing Generator
# ----------------------------------------------

def directory_listing(dir_path, url_path):
    """Generate an HTML page listing the contents of a directory."""
    entries = sorted(os.listdir(dir_path))

    rows = ""
    if url_path != "/":
        rows += '<tr><td>[DIR]</td><td><a href="../">../</a></td><td>-</td><td>-</td></tr>\n'

    for entry in entries:
        full_path = os.path.join(dir_path, entry)
        stat = os.stat(full_path)
        mod_time = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")

        if os.path.isdir(full_path):
            icon = "[DIR]"
            name = f'<a href="{urllib.parse.quote(entry)}/">{entry}/</a>'
            size = "-"
        else:
            icon = "[FILE]"
            name = f'<a href="{urllib.parse.quote(entry)}">{entry}</a>'
            size = format_size(stat.st_size)

        rows += f"<tr><td>{icon}</td><td>{name}</td><td>{size}</td><td>{mod_time}</td></tr>\n"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Index of {url_path}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            max-width: 900px; margin: 2rem auto; padding: 0 1rem;
            background: #f8f9fa; color: #333;
        }}
        h1 {{ color: #2c3e50; border-bottom: 2px solid #3498db; padding-bottom: 0.5rem; }}
        table {{ width: 100%; border-collapse: collapse; background: white;
                border-radius: 8px; overflow: hidden;
                box-shadow: 0 1px 4px rgba(0,0,0,0.06); }}
        th {{ background: #3498db; color: white; text-align: left; padding: 0.75rem 1rem; }}
        td {{ padding: 0.6rem 1rem; border-bottom: 1px solid #eee; }}
        tr:hover {{ background: #f0f7ff; }}
        a {{ color: #2980b9; text-decoration: none; }}
        a:hover {{ text-decoration: underline; }}
        .footer {{ margin-top: 2rem; text-align: center; color: #999; font-size: 0.85rem; }}
    </style>
</head>
<body>
    <h1>Index of {url_path}</h1>
    <table>
        <tr><th></th><th>Name</th><th>Size</th><th>Last Modified</th></tr>
        {rows}
    </table>
    <p class="footer">SimpleHTTP/1.0 - Python Socket Server</p>
</body>
</html>"""

def format_size(size_bytes):
    """Convert bytes to human-readable format (e.g., 1.2 KB, 3.4 MB)."""
    for unit in ["B", "KB", "MB", "GB"]:
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}" if unit != "B" else f"{size_bytes} B"
        size_bytes /= 1024
    return f"{size_bytes:.1f} TB"

# ----------------------------------------------
#  Request Handlers
# ----------------------------------------------

def handle_get(request):
    """
    Handle GET requests - serve files or directory listings.

    Security: Prevents directory traversal attacks by resolving
    the real path and ensuring it stays within WEB_ROOT.
    """
    # Map URL path to filesystem path
    if request.path == "/":
        filepath = os.path.join(WEB_ROOT, "index.html")
        if not os.path.exists(filepath):
            # No index.html - show directory listing
            response = HTTPResponse(200)
            response.set_body(directory_listing(WEB_ROOT, "/"))
            return response
    else:
        filepath = os.path.join(WEB_ROOT, request.path.lstrip("/"))

    # Security check: prevent directory traversal (e.g., ../../etc/passwd)
    real_path = os.path.realpath(filepath)
    if not real_path.startswith(os.path.realpath(WEB_ROOT)):
        response = HTTPResponse(403)
        response.set_body(error_page(403, "Forbidden", "Access denied."))
        return response

    # If path is a directory, look for index.html or show listing
    if os.path.isdir(real_path):
        index_path = os.path.join(real_path, "index.html")
        if os.path.exists(index_path):
            filepath = index_path
        else:
            response = HTTPResponse(200)
            url_path = request.path if request.path.endswith("/") else request.path + "/"
            response.set_body(directory_listing(real_path, url_path))
            return response

    # Serve the file
    if os.path.exists(filepath) and os.path.isfile(filepath):
        try:
            with open(filepath, "rb") as f:
                content = f.read()

            mime_type = get_mime_type(filepath)
            response = HTTPResponse(200)
            response.set_body(content, mime_type)
            return response

        except PermissionError:
            response = HTTPResponse(403)
            response.set_body(error_page(403, "Forbidden", "Cannot read this file."))
            return response
    else:
        response = HTTPResponse(404)
        response.set_body(error_page(404, "Not Found", f"The path <code>{request.path}</code> does not exist."))
        return response


def handle_post(request):
    """
    Handle POST requests - accept form data or file uploads.

    Supports:
      - application/x-www-form-urlencoded (standard form data)
      - multipart/form-data (file uploads)
      - text/plain and application/json (raw body)
    """
    content_type = request.headers.get("content-type", "")

    # Check request size
    if len(request.body) > MAX_REQUEST_SIZE:
        response = HTTPResponse(413)
        response.set_body(error_page(413, "Payload Too Large", "Maximum upload size is 10 MB."))
        return response

    # Route to upload handler
    if request.path == "/upload":
        return handle_upload(request, content_type)

    # Handle form submissions
    if "application/x-www-form-urlencoded" in content_type:
        form_data = urllib.parse.parse_qs(request.body.decode("utf-8"))

        response = HTTPResponse(200)
        # Build a confirmation page showing received form data
        fields_html = ""
        for key, values in form_data.items():
            for val in values:
                fields_html += f"<tr><td><strong>{key}</strong></td><td>{val}</td></tr>"

        body = f"""<!DOCTYPE html>
<html><head><title>Form Received</title>
<style>
    body {{ font-family: sans-serif; max-width: 600px; margin: 2rem auto; padding: 1rem; }}
    table {{ border-collapse: collapse; width: 100%; }}
    td {{ padding: 0.5rem 1rem; border: 1px solid #ddd; }}
    .success {{ color: #27ae60; }}
</style>
</head><body>
    <h1 class="success">Form Data Received</h1>
    <table>{fields_html}</table>
    <p><a href="/">Back to Home</a></p>
</body></html>"""
        response.set_body(body)
        return response

    # Handle JSON or plain text POST
    response = HTTPResponse(200)
    response.set_body(f"""<!DOCTYPE html>
<html><head><title>POST Received</title>
<style>body {{ font-family: sans-serif; max-width: 600px; margin: 2rem auto; padding: 1rem; }}
pre {{ background: #f4f4f4; padding: 1rem; border-radius: 8px; overflow-x: auto; }}
.success {{ color: #27ae60; }}</style>
</head><body>
    <h1 class="success">POST Data Received</h1>
    <p><strong>Content-Type:</strong> {content_type or 'not specified'}</p>
    <p><strong>Body Size:</strong> {len(request.body)} bytes</p>
    <pre>{request.body.decode('utf-8', errors='replace')[:2000]}</pre>
    <p><a href="/">Back to Home</a></p>
</body></html>""")
    return response


def handle_upload(request, content_type):
    """
    Handle multipart/form-data file uploads.

    Multipart encoding splits the body into parts separated by a boundary:
        --boundary\r\n
        Content-Disposition: form-data; name="file"; filename="photo.jpg"\r\n
        Content-Type: image/jpeg\r\n
        \r\n
        [file bytes]
        \r\n--boundary--
    """
    os.makedirs(UPLOAD_DIR, exist_ok=True)

    if "multipart/form-data" not in content_type:
        response = HTTPResponse(400)
        response.set_body(error_page(400, "Bad Request", "File upload requires multipart/form-data."))
        return response

    try:
        # Extract boundary from Content-Type header
        boundary = None
        for part in content_type.split(";"):
            part = part.strip()
            if part.startswith("boundary="):
                boundary = part.split("=", 1)[1].strip('"')
                break

        if not boundary:
            response = HTTPResponse(400)
            response.set_body(error_page(400, "Bad Request", "Missing multipart boundary."))
            return response

        # Split body by boundary markers
        parts = request.body.split(f"--{boundary}".encode())
        saved_files = []

        for part in parts:
            if b"filename=" not in part:
                continue

            # Parse part headers
            if b"\r\n\r\n" not in part:
                continue

            part_header, part_body = part.split(b"\r\n\r\n", 1)

            # Remove trailing \r\n
            if part_body.endswith(b"\r\n"):
                part_body = part_body[:-2]

            # Extract filename from Content-Disposition header
            header_str = part_header.decode("utf-8", errors="replace")
            filename = None
            for line in header_str.split("\r\n"):
                if "filename=" in line:
                    # Extract value between quotes
                    start = line.index('filename="') + 10
                    end = line.index('"', start)
                    filename = os.path.basename(line[start:end])  # Sanitize
                    break

            if filename and part_body:
                save_path = os.path.join(UPLOAD_DIR, filename)
                with open(save_path, "wb") as f:
                    f.write(part_body)
                saved_files.append(filename)

        if saved_files:
            files_list = "".join(f"<li>{f}</li>" for f in saved_files)
            response = HTTPResponse(201)
            response.set_body(f"""<!DOCTYPE html>
<html><head><title>Upload Successful</title>
<style>body {{ font-family: sans-serif; max-width: 600px; margin: 2rem auto; padding: 1rem; }}
.success {{ color: #27ae60; }}</style>
</head><body>
    <h1 class="success">Files Uploaded Successfully</h1>
    <ul>{files_list}</ul>
    <p><strong>{len(saved_files)}</strong> file(s) saved to server.</p>
    <p><a href="/">Back to Home</a></p>
</body></html>""")
            return response
        else:
            response = HTTPResponse(400)
            response.set_body(error_page(400, "Bad Request", "No files found in upload."))
            return response

    except Exception as e:
        error_logger.error(f"Upload error: {e}")
        response = HTTPResponse(500)
        response.set_body(error_page(500, "Internal Server Error", "Upload processing failed."))
        return response

# ----------------------------------------------
#  Client Connection Handler
# ----------------------------------------------

def handle_client(client_socket, client_address):
    """
    Handle a single client connection in its own thread.

    Supports HTTP/1.1 keep-alive: the connection stays open
    for multiple requests until the client closes it or the
    timeout expires.
    """
    client_socket.settimeout(KEEP_ALIVE_TIMEOUT)
    keep_alive = True

    try:
        while keep_alive:
            # -- Step 1: Read the request from the socket --
            raw_data = b""
            try:
                while True:
                    chunk = client_socket.recv(BUFFER_SIZE)
                    if not chunk:
                        return  # Client disconnected
                    raw_data += chunk

                    # Check if we've received the full headers
                    if b"\r\n\r\n" in raw_data:
                        # Check if there's a body to read (Content-Length)
                        header_end = raw_data.index(b"\r\n\r\n") + 4
                        headers_text = raw_data[:header_end].decode("utf-8", errors="replace")

                        content_length = 0
                        for line in headers_text.split("\r\n"):
                            if line.lower().startswith("content-length:"):
                                content_length = int(line.split(":")[1].strip())
                                break

                        body_received = len(raw_data) - header_end
                        if body_received >= content_length:
                            break  # Complete request received

            except socket.timeout:
                return  # Connection timed out - close gracefully

            if not raw_data:
                return

            # -- Step 2: Parse the HTTP request --
            request = HTTPRequest(raw_data)

            if not request.valid:
                response = HTTPResponse(400)
                response.set_body(error_page(400, "Bad Request", "Could not parse the HTTP request."))
                response.set_keep_alive(False)
                client_socket.sendall(response.build())
                return

            # -- Step 3: Route to the appropriate handler --
            start_time = time.time()

            if request.method == "GET":
                response = handle_get(request)
            elif request.method == "POST":
                response = handle_post(request)
            elif request.method == "HEAD":
                response = handle_get(request)
                response.body = b""  # HEAD = GET without body
            else:
                response = HTTPResponse(405)
                response.set_body(error_page(405, "Method Not Allowed",
                    f"The method {request.method} is not supported."))

            # -- Step 4: Set connection persistence --
            keep_alive = request.wants_keep_alive()
            response.set_keep_alive(keep_alive)

            # -- Step 5: Send the response --
            client_socket.sendall(response.build())

            # -- Step 6: Log the request --
            elapsed = (time.time() - start_time) * 1000  # ms
            log_entry = (
                f'{client_address[0]} - [{datetime.now().strftime("%d/%b/%Y:%H:%M:%S %z")}] '
                f'"{request.method} {request.path} {request.version}" '
                f'{response.status_code} {len(response.body)} {elapsed:.1f}ms'
            )
            access_logger.info(log_entry)

    except ConnectionResetError:
        pass  # Client disconnected abruptly - normal behavior
    except BrokenPipeError:
        pass  # Client closed connection while we were writing
    except Exception as e:
        error_logger.error(f"Error handling {client_address}: {e}")
    finally:
        client_socket.close()

# ----------------------------------------------
#  Server Main Loop
# ----------------------------------------------

def start_server(host=HOST, port=PORT):
    """
    Start the HTTP server.

    Flow:
      1. Create a TCP socket
      2. Bind to the specified host:port
      3. Listen for incoming connections
      4. For each connection, spawn a new thread
    """
    # Create TCP socket (AF_INET = IPv4, SOCK_STREAM = TCP)
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    # Allow port reuse - prevents "Address already in use" errors during development
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    # Bind the socket to the address
    server_socket.bind((host, port))

    # Start listening - backlog of 10 queued connections
    server_socket.listen(10)

    print("=" * 60)
    print(f"  SimpleHTTP Server v1.0")
    print(f"  Listening on http://{host}:{port}")
    print(f"  Web root:    {WEB_ROOT}")
    print(f"  Upload dir:  {UPLOAD_DIR}")
    print(f"  Log dir:     {LOG_DIR}")
    print("=" * 60)
    print("  Press Ctrl+C to stop the server\n")

    try:
        while True:
            # Accept a new connection (blocks until a client connects)
            client_socket, client_address = server_socket.accept()

            # Spawn a thread for each client - allows concurrent connections
            thread = threading.Thread(
                target=handle_client,
                args=(client_socket, client_address),
                daemon=True  # Thread dies when main thread exits
            )
            thread.start()

    except KeyboardInterrupt:
        print("\n\n  Server shutting down gracefully...")
    finally:
        server_socket.close()
        print("  Server stopped.")


if __name__ == "__main__":
    port = PORT
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            print(f"Invalid port: {sys.argv[1]}")
            sys.exit(1)

    start_server(port=port)