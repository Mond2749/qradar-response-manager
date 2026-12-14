"""압축을 푼 Mock 프로필의 localhost에서만 실행하는 오프라인 통합 점검."""
import json
import sys
import urllib.request as url

opener = url.build_opener(url.ProxyHandler({}))
base = "http://127.0.0.1:" + str(int(sys.argv[1]))


def request(path, body=None, method=None):
    req = url.Request(base + "/api/v1/" + path, method=method,
                      data=json.dumps(body).encode() if body is not None else None,
                      headers={"Content-Type": "application/json"})
    with opener.open(req, timeout=15) as res:
        return json.load(res)


assert request("health") == {"status": "ok"}
cfg = request("integration/settings")
assert cfg["mode"] == "mock" and cfg["verify_ssl"] and not cfg["auto_collect"] and not cfg["has_token"]
assert request("integration/preflight", {})["PostgreSQL"].startswith("연결 성공")
for path in ("/", "/responses", "/integrations", "/docs", "/swagger/swagger-ui-bundle.js", "/openapi.json"):
    assert opener.open(base + path, timeout=5).status == 200
if sys.argv[2] == "empty":
    assert request("services") == request("subjects") == []
    print("PASS isolated empty DB")
    sys.exit()
if sys.argv[2] == "init":
    assert len(request("services")) == 2
    request("policies", {"name":"오프라인 검증", "service_id":1})
    assert request("integration/probe",{"mode":"mock","kind":"offenses","offense_id":7001})["count"] == 1
    preview = request("integration/ariel/preview", {"mode":"mock","kind":"ariel","offense_id":7001,"policy_id":1})
    assert "INOFFENSE(7001)" in preview["query"]
    r = request("integration/ariel/confirm", {"preview_id": preview["preview_id"]})
    assert r["success"] and r["count"] == 5
    request("offenses/collect", {})
    s = request("subjects")[0]
    result = request("subjects/progress", {"targets":[{"id":s["id"],"version":s["progress_version"]}],
                     "progress":"소명 완료","review_comment":"오프라인 시험"}, "PATCH")
    assert result["changed"] == 1
assert any(p["name"] == "오프라인 검증" for p in request("policies"))
assert request("subjects/stats")["counts"]["소명 완료"] == 1
assert request("subjects/history")[0]["review_comment"] == "오프라인 시험"
print("PASS", sys.argv[2], "health, SPA, Swagger, policy, mock, AQL, status and history")
