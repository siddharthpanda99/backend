"""Wave 0 honesty tests for stepper HTTP labelling.

The stepper preview never executes the workflow engine (it emits synthetic
outputs — see common_lib ``test_stepper_executor_synthetic``). The HTTP layer
must say so on every response: additive top-level ``synthetic: true`` and
``engine_note`` on both the execute response and the stream (terminal)
payload. Existing fields are unchanged.
"""

import uuid

import pytest

from app.modules.workflows.routes.stepper_routes import (
    _stepper_status_payload,
    execute_stepper,
)
from common_lib.modules.workflows.stepper.schemas import (
    STEPPER_ENGINE_NOTE,
    StepperExecutionRequest,
)


class _FakeRegistry:
    def get_workflow(self, workflow_id):
        return {"id": workflow_id, "nodes": [], "edges": []}


class _FakeExecutor:
    async def execute(self, workflow_id, initial_values, start_step, client_id):
        return uuid.uuid4()


@pytest.mark.asyncio
async def test_execute_response_labels_synthetic_preview(monkeypatch):
    monkeypatch.setattr(
        "common_lib.modules.workflows.standard.registry.workflow_registry.WorkflowRegistry",
        _FakeRegistry,
    )
    request = StepperExecutionRequest(workflow_id="wf-1", initial_values={})
    response = await execute_stepper("wf-1", request, executor=_FakeExecutor())
    # Existing fields unchanged.
    assert response.status == "running"
    assert response.current_step == 0
    assert "/execute/stream" in response.stream_url
    # Additive Wave 0 labelling.
    assert response.synthetic is True
    assert response.engine_note == STEPPER_ENGINE_NOTE
    assert "does not execute the workflow engine" in response.engine_note


def test_stream_status_payload_labels_synthetic_preview():
    execution_id = uuid.uuid4()
    payload = _stepper_status_payload(
        {
            "id": execution_id,
            "status": "completed",
            "current_step": 1,
            "total_steps": 1,
            "step_status": {0: "completed"},
            "node_status": {"n1": "completed"},
            "outputs": {"n1": {"output": {"synthetic": True}}},
            "error": None,
        }
    )
    # Existing fields unchanged.
    assert payload["execution_id"] == str(execution_id)
    assert payload["status"] == "completed"
    assert payload["total_steps"] == 1
    # Additive labelling, present on the terminal payload too.
    assert payload["synthetic"] is True
    assert payload["engine_note"] == STEPPER_ENGINE_NOTE
