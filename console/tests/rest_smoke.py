#!/usr/bin/env python3
"""Exercise one freshly started local diagnostic process. Refuse an occupied port."""
import http.client
import json
import socket
import subprocess
import sys
import time

HOST, PORT = "127.0.0.1", 18798
ORIGIN = f"{HOST}:{PORT}"

def call(path, *, host=ORIGIN, method="GET", headers=()):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=3)
    try:
        conn.putrequest(method, path, skip_host=True)
        conn.putheader("Host", host)
        for key, value in headers:
            conn.putheader(key, value)
        conn.endheaders()
        response = conn.getresponse()
        assert response.getheader("Access-Control-Allow-Origin") is None
        assert response.getheader("Cache-Control") == "no-store"
        return response.status, response.read(), response
    finally:
        conn.close()

with socket.socket() as probe:
    probe.bind((HOST, PORT))

with subprocess.Popen([sys.argv[1], "serve-ui"], stderr=subprocess.PIPE, text=True) as process:
    try:
        for _ in range(30):
            assert process.poll() is None, "Console failed to start"
            try:
                status, html, headers = call("/")
                break
            except ConnectionRefusedError:
                time.sleep(0.1)
        else:
            raise AssertionError("Console never started")
        assert status == 200 and b"MicroRunner Linux" in html
        assert "frame-ancestors 'none'" in headers.getheader("Content-Security-Policy")
        assert call("/console.js")[0] == 200
        assert call("/console.css")[0] == 200
        assert json.loads(call("/api/v1/status")[1])["pairing"]["linked"] is False
        assert json.loads(call("/api/v1/runtime")[1])["qualification"] == "not_run"
        setup = json.loads(call("/api/v1/setup")[1])
        assert setup["qualified"] is False and setup["automatically_starts_runtime"] is False
        assert setup["planning_baseline_mib"] == 1024
        assert setup["word_pdf_lab_suggested_mib"] >= setup["word_pdf_wsl_sample_preload_mib"]
        system = json.loads(call("/api/v1/system")[1])
        assert system["scope"] == "host"
        assert system["cpu_threads"] is None or system["cpu_threads"] >= 1
        assert system["root_filesystem"]["total_bytes"] >= system["root_filesystem"]["available_bytes"] >= 0
        assert any(i["name"] == "lo" for i in system["interfaces"])
        for path in ("services", "jobs", "events"):
            assert json.loads(call(f"/api/v1/{path}")[1]) == {"availability": "not_connected", "rows": []}
        assert call("/", host="other.invalid")[0] == 400
        assert call("/", headers=(("Host", ORIGIN),))[0] == 400
        assert call("/", headers=(("Origin", "https://example.invalid"),))[0] == 400
        assert call("/api/v1/status", method="POST")[0] == 405
        assert call("/unexpected")[0] == 404
        assert call("/api/v1/status?unused=1")[0] == 400
        print("DEBIAN_REST_SMOKE_PASS")
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)
