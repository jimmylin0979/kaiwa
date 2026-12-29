def test_browsers_check_for_updated_files(start_instance):
    client = start_instance()
    for path in ("/", "/sw.js", "/static/app.js", "/static/style.css"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"


def test_unchanged_files_are_not_sent_again(start_instance):
    client = start_instance()
    etag = client.get("/static/app.js").headers["etag"]
    response = client.get("/static/app.js", headers={"If-None-Match": etag})
    assert response.status_code == 304
    assert response.headers["cache-control"] == "no-cache"


def test_service_worker_can_control_the_whole_app(start_instance):
    response = start_instance().get("/sw.js")  # from the root, not /static
    assert "javascript" in response.headers["content-type"]
