# SimpleHTTP — Multithreaded HTTP/1.1 Server from Scratch

A fully functional HTTP/1.1 server built using Python's raw `socket` library. No high-level HTTP frameworks are used — every request is parsed and every response is constructed manually at the byte level.

**Course:** CSCI Computer Networks — Final Project  
**Author:** Adan  
**Date:** Spring 2026

---

## Features

- **GET Requests** — Serve static files (HTML, CSS, JS, images) with correct MIME types
- **POST Requests** — Accept form data (`application/x-www-form-urlencoded`) and file uploads (`multipart/form-data`)
- **Multithreaded** — Each client connection runs in its own thread for concurrent handling
- **HTTP/1.1 Keep-Alive** — Persistent connections with configurable timeout
- **Directory Listing** — Auto-generated index pages when no `index.html` exists
- **Access Logging** — Apache-style log format with timestamps, IPs, status codes, and response times
- **Security** — Directory traversal prevention, request size limits, filename sanitization
- **Custom Error Pages** — Styled 400, 403, 404, 405, 413, and 500 error responses

---

## Project Structure

```
http-server/
├── server.py          # Main server (all logic in one file)
├── www/               # Web root — files served from here
│   ├── index.html     # Homepage with forms and test links
│   ├── about.html     # About page (architecture details)
│   ├── css/
│   │   └── style.css  # Stylesheet
│   └── js/
│       └── app.js     # Sample JavaScript
├── uploads/           # Uploaded files stored here
├── logs/              # Access and error logs
│   ├── access.log
│   └── error.log
└── README.md
```

---

## Quick Start

### Requirements
- Python 3.8+ (no external dependencies!)

### Run the Server
```bash
# Default port (8080)
python server.py

# Custom port
python server.py 9090
```

### Test It
1. Open `http://localhost:8080` in your browser
2. Try the form submission (POST test)
3. Try uploading a file
4. Click "404 Test" to see the error page
5. Check `logs/access.log` for request logs

### Test with curl
```bash
# GET request
curl http://localhost:8080/

# POST form data
curl -X POST -d "name=Adan&message=Hello" http://localhost:8080/submit

# Upload a file
curl -X POST -F "file=@photo.jpg" http://localhost:8080/upload

# View response headers
curl -I http://localhost:8080/
```

---

## Network Concepts Demonstrated

| Concept | Implementation |
|---------|---------------|
| TCP Sockets | `socket.socket(AF_INET, SOCK_STREAM)` — connection-oriented transport |
| HTTP Protocol | Manual parsing of request lines, headers, and bodies |
| Request/Response | Full HTTP/1.1 message format with status codes |
| Concurrency | `threading.Thread` per client connection |
| MIME Types | Content-Type detection by file extension |
| Keep-Alive | Persistent connections with timeout |
| URL Encoding | Decoding `%20`, query parameters, path traversal prevention |
| Logging | Apache Combined Log Format to file and stdout |

---

## How It Works

```
Browser                          Server
  |                                |
  |  ---- TCP SYN ------------→   |  (OS handles 3-way handshake)
  |  ← -- TCP SYN-ACK --------   |
  |  ---- TCP ACK ------------→   |
  |                                |
  |  ---- HTTP GET / ----------→  |  socket.recv() reads raw bytes
  |                                |  HTTPRequest._parse() extracts method, path, headers
  |                                |  handle_get() maps path → file, reads content
  |                                |  HTTPResponse.build() assembles status + headers + body
  |  ← -- HTTP 200 OK ---------  |  socket.sendall() sends response bytes
  |  ← -- [HTML content] ------  |
  |                                |
  |  (keep-alive: wait for        |  (loop back to recv() with timeout)
  |   next request or timeout)    |
```

---

## Sample Access Log

```
127.0.0.1 - [24/Mar/2026:14:30:00 ] "GET / HTTP/1.1" 200 4523 1.2ms
127.0.0.1 - [24/Mar/2026:14:30:00 ] "GET /css/style.css HTTP/1.1" 200 2891 0.4ms
127.0.0.1 - [24/Mar/2026:14:30:05 ] "POST /submit HTTP/1.1" 200 312 0.8ms
127.0.0.1 - [24/Mar/2026:14:30:10 ] "GET /nonexistent HTTP/1.1" 404 1205 0.3ms
```

---

## License

This project was created for educational purposes as part of a university networks course.
