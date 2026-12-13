def train_lease_model():
    """Lease scoring is rule-based: there is no labelled outcome or data source to learn from yet."""
    return {"trained": False, "reason": "rule-based scorer; no training data/labels available"}
