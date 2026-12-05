import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to test frontend/shared/api.js")
def test_frontend_api_client_error_envelope_204_and_401_cache_clear():
    api_js_path = Path(__file__).resolve().parents[1] / "frontend" / "shared" / "api.js"
    script = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

const code = fs.readFileSync(process.argv[1], "utf8");

async function run() {
  let sessionCalls = 0;
  let nextResponse = null;

  const windowObj = {
    CapacityConnectConfig: { API_BASE_URL: "https://api.example.test/api/v1/" },
    supabaseClient: {
      auth: {
        async getSession() {
          sessionCalls += 1;
          return { data: { session: { access_token: "tok-" + sessionCalls } }, error: null };
        }
      }
    }
  };

  const sandbox = {
    window: windowObj,
    console,
    AbortController,
    setTimeout,
    clearTimeout,
    fetch: async (_url, _opts) => nextResponse
  };
  vm.runInNewContext(code, sandbox);
  const API = windowObj.CapacityConnectAPI;

  // 1. Backend {"error": {"code", "message", "details"}} envelope is surfaced.
  nextResponse = {
    ok: false,
    status: 409,
    headers: { get: (h) => (h.toLowerCase() === "content-type" ? "application/json" : null) },
    text: async () => JSON.stringify({
      error: {
        code: "course_has_enrollments",
        message: "3 trainee(s) are enrolled. Archive the course instead of deleting it.",
        details: [{ field: "course_id" }]
      }
    })
  };
  await assert.rejects(
    () => API.del("courses/123"),
    (err) => {
      assert.strictEqual(err.message, "3 trainee(s) are enrolled. Archive the course instead of deleting it.");
      assert.strictEqual(err.status, 409);
      assert.strictEqual(err.code, "course_has_enrollments");
      assert.strictEqual(JSON.stringify(err.details), JSON.stringify([{ field: "course_id" }]));
      return true;
    }
  );

  // 2. Fallback to body.detail remains supported.
  nextResponse = {
    ok: false,
    status: 400,
    headers: { get: () => "application/json" },
    text: async () => JSON.stringify({ detail: "Legacy detail message" })
  };
  await assert.rejects(
    () => API.get("legacy"),
    (err) => err.message === "Legacy detail message" && err.status === 400
  );

  // 3. 204 No Content with application/json header returns null without throwing.
  nextResponse = {
    ok: true,
    status: 204,
    headers: { get: () => "application/json" },
    text: async () => { throw new Error("should not read body on 204"); }
  };
  const delResult = await API.del("courses/456");
  assert.strictEqual(delResult, null);

  // 4. 401 clears the 15-second token cache so the next request fetches a fresh session.
  const callsBefore401 = sessionCalls;
  nextResponse = {
    ok: false,
    status: 401,
    headers: { get: () => "application/json" },
    text: async () => JSON.stringify({ error: { code: "unauthenticated", message: "Not authenticated" } })
  };
  await assert.rejects(() => API.get("auth/me"), (err) => err.status === 401 && err.code === "unauthenticated");

  nextResponse = {
    ok: true,
    status: 200,
    headers: { get: () => "application/json" },
    text: async () => JSON.stringify({ ok: true })
  };
  const okBody = await API.get("auth/me");
  assert.strictEqual(okBody.ok, true);
  assert.strictEqual(sessionCalls, callsBefore401 + 1);
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
    proc = subprocess.run(
        ["node", "-e", script, str(api_js_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
