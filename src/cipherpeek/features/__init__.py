"""The shared feature extractor (tabular, sequence, truncation) used for both training and
live inference. Pure functions, no global state, versioned by FEATURE_VERSION.

Import rules: may import `common` only. Must never import `tunnel`, `collector` or `console`.
"""
