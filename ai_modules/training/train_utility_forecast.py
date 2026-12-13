def train_utility_model():
    """Utility forecast is rule-based: there is no labelled outcome or data source to learn from yet."""
    return {"trained": False, "reason": "rule-based scorer; no training data/labels available"}
