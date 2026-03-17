"""
LLM package: AI pattern learning and LLM provider abstraction.
"""
try:
    from .pattern_learning import LLMPatternLearner
    __all__ = ["LLMPatternLearner"]
except ImportError:
    LLMPatternLearner = None
    __all__ = []
