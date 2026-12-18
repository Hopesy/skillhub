"""Self-contained generic project and term-rule fixtures for unit tests."""
from __future__ import annotations
import json
from pathlib import Path

import project_registry as registry

SAMPLE_PROJECTS = [
    {
        "id": "alpha",
        "name": "数据采集",
        "short": "数据采集",
        "code": "AlphaApp",
        "color": "#277f74",
        "aliases": ["AlphaApp", "数据采集", "采集端"],
        "roots": ["Desktop/AlphaApp", "Desktop/AlphaDocs/Plan"],
    },
    {
        "id": "beta",
        "name": "智能标注",
        "short": "智能标注",
        "code": "BetaTag",
        "color": "#6581c3",
        "aliases": ["BetaTag", "智能标注"],
        "roots": ["Desktop/BetaTag"],
    },
    {
        "id": "gamma",
        "name": "协同平台",
        "short": "协同平台",
        "code": "GammaHub",
        "color": "#bb8a43",
        "aliases": ["GammaHub", "协同平台"],
        "roots": ["Desktop/GammaHub"],
    },
    {
        "id": "delta",
        "name": "图纸分析",
        "short": "图纸分析",
        "code": "DeltaTrace",
        "color": "#9779a8",
        "aliases": ["DeltaTrace", "图纸分析"],
        "roots": ["Desktop/DeltaTrace"],
    },
]

SAMPLE_TERM_RULES = [
    {
        "pattern": r"(?<!客户管理系统 )\bCRM\b",
        "message": "中的 CRM 使用完整名称“客户管理系统 CRM”。",
    }
]


def install_sample_registry(testcase, home: Path, *, with_term_rules: bool = True) -> Path:
    original_registry = registry.REGISTRY_PATH
    original_terms = registry.TERM_RULES_PATH
    config = home / "test-projects.json"
    config.write_text(json.dumps(SAMPLE_PROJECTS, ensure_ascii=False, indent=2), encoding="utf-8")
    rules = home / "test-term-rules.json"
    rules.write_text(json.dumps(SAMPLE_TERM_RULES if with_term_rules else [], ensure_ascii=False, indent=2), encoding="utf-8")
    registry.TERM_RULES_PATH = rules
    registry.refresh(config)

    def restore():
        registry.TERM_RULES_PATH = original_terms
        registry.refresh(original_registry)

    testcase.addCleanup(restore)
    return config
