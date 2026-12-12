from app.engine import evaluate_condition, matches_context

def test_numeric_boundaries():
    # Your exact boundary cases!
    assert evaluate_condition(15, "gte", 15) is True
    assert evaluate_condition(15, "gt", 15) is False
    assert evaluate_condition(14, "gte", 15) is False
    assert evaluate_condition(10, "lte", 10) is True
    assert evaluate_condition(10, "lt", 10) is False

def test_string_and_list_operators():
    assert evaluate_condition("youtube", "eq", "youtube") is True
    assert evaluate_condition("vscode", "neq", "youtube") is True
    assert evaluate_condition("instagram", "in", ["youtube", "instagram", "reddit"]) is True

def test_type_mismatch_does_not_crash():
    # If a client accidentally sends text instead of a number, it should safely return False
    assert evaluate_condition("twenty", "gte", 15) is False

def test_context_filtering():
    rule_context = {"session_mode": "study"}
    assert matches_context({"scroll_minutes": 20, "session_mode": "study"}, rule_context) is True
    assert matches_context({"scroll_minutes": 20, "session_mode": "relax"}, rule_context) is False
    assert matches_context({"scroll_minutes": 20}, None) is True
