from tasklog.store import TaskStore


def test_add_and_get():
    s = TaskStore()
    t = s.add("a")
    assert s.get(t.id).title == "a"
