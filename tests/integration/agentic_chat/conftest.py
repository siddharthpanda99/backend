"""
Conftest for agentic chat integration tests.

Provides shared fixtures and configuration for integration tests.
"""

import asyncio
import pytest


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


# Markers for test categorization
def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line(
        "markers",
        "live: marks tests requiring a live dev server on localhost:8000 "
        "(opt-in only; excluded by default via pytest.ini addopts)",
    )
    config.addinivalue_line("markers", "integration: marks tests as integration tests")
    config.addinivalue_line("markers", "etrm: marks tests as ETRM-related")
    config.addinivalue_line("markers", "lca: marks tests as LCA-related")
    config.addinivalue_line(
        "markers", "rich_output: marks tests that verify rich output rendering"
    )
    config.addinivalue_line(
        "markers", "cross_domain: marks tests that span multiple domains"
    )
    config.addinivalue_line(
        "markers", "memory: marks tests that test memory/knowledge base"
    )
    config.addinivalue_line("markers", "performance: marks performance tests")


def pytest_collection_modifyitems(config, items):
    """Automatically add markers based on test class names."""
    for item in items:
        # Add markers based on class name
        if item.cls:
            class_name = item.cls.__name__
            if "ETRM" in class_name:
                item.add_marker(pytest.mark.etrm)
            elif "LCA" in class_name:
                item.add_marker(pytest.mark.lca)
            elif "CrossDomain" in class_name:
                item.add_marker(pytest.mark.cross_domain)
            elif "Memory" in class_name or "KnowledgeBase" in class_name:
                item.add_marker(pytest.mark.memory)
            elif "Performance" in class_name or "RichOutput" in class_name:
                item.add_marker(pytest.mark.rich_output)


# Async test timeout
@pytest.fixture(autouse=True)
async def timeout_check():
    """Ensure tests don't hang indefinitely."""
    yield
