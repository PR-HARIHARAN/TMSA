# SSE Event Contract (`StreamEvent`)

Generated from `talent_scout.api.events.StreamEvent`.

## Transport
- `Content-Type: text/event-stream` (`Cache-Control: no-cache`, `X-Accel-Buffering: no`, `retry: 3000`)
- SSE framing: `id: <seq>`, `event: <type>`, `data: <json>`
- Reconnect via `Last-Event-ID` header or `?after_seq=<seq>`
- Max `data` size: `16384` bytes (larger payloads truncated with summary reference)

## Event Examples

### `run.status`
```json
{
  "seq": 1,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "run.status",
  "data": {
    "status": "running",
    "reason": null
  }
}
```

### `step.started`
```json
{
  "seq": 2,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "step.started",
  "data": {
    "node": "plan_search",
    "label": "Planning search",
    "index": 3
  }
}
```

### `step.completed`
```json
{
  "seq": 3,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "step.completed",
  "data": {
    "node": "plan_search",
    "label": "Planning search",
    "index": 3,
    "summary": "Country=in, 2 title variants",
    "duration_ms": 42.5
  }
}
```

### `status.text`
```json
{
  "seq": 4,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "status.text",
  "data": {
    "text": "Searching 'Data Analyst' in Bangalore, page 1 of 4",
    "node": "fetch_postings"
  }
}
```

### `message.started`
```json
{
  "seq": 5,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "message.started",
  "data": {
    "message_id": "msg-1",
    "channel": "assistant"
  }
}
```

### `message.delta`
```json
{
  "seq": 6,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "message.delta",
  "data": {
    "message_id": "msg-1",
    "channel": "assistant",
    "delta": "Analysed 99 "
  }
}
```

### `message.completed`
```json
{
  "seq": 7,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "message.completed",
  "data": {
    "message_id": "msg-1",
    "channel": "assistant",
    "text": "Analysed 99 postings for Data Analyst in Bangalore."
  }
}
```

### `tool.call.started`
```json
{
  "seq": 8,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "tool.call.started",
  "data": {
    "tool_call_id": "tc-1",
    "name": "search_jobs",
    "label": "Adzuna Job Search",
    "args": {
      "what": "Data Analyst",
      "where": "Bangalore",
      "country": "in",
      "page": 1
    },
    "node": "fetch_postings"
  }
}
```

### `tool.call.progress`
```json
{
  "seq": 9,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "tool.call.progress",
  "data": {
    "tool_call_id": "tc-1",
    "kind": "rate_limit_wait",
    "detail": {
      "wait_seconds": 0.8
    }
  }
}
```

### `tool.call.completed`
```json
{
  "seq": 10,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "tool.call.completed",
  "data": {
    "tool_call_id": "tc-1",
    "duration_ms": 640.2,
    "attempts": 2,
    "result_summary": {
      "returned": 50,
      "total_count": 310
    },
    "artifact_ref": "/api/runs/11111111-1111-1111-1111-111111111111/postings"
  }
}
```

### `tool.call.failed`
```json
{
  "seq": 11,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "tool.call.failed",
  "data": {
    "tool_call_id": "tc-2",
    "error_code": "adzuna_timeout",
    "message": "Upstream request timed out after retries.",
    "retryable": true,
    "attempts": 3
  }
}
```

### `batch.progress`
```json
{
  "seq": 12,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "batch.progress",
  "data": {
    "stage": "analyse_batch",
    "done": 2,
    "total": 3,
    "failed": 0,
    "item_label": "Batch 2 of 3"
  }
}
```

### `search.broadened`
```json
{
  "seq": 13,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "search.broadened",
  "data": {
    "retry_number": 1,
    "change": "Added broader title variants and widened max_days_old to 60."
  }
}
```

### `interrupt.requested`
```json
{
  "seq": 14,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "interrupt.requested",
  "data": {
    "interrupt_id": "int-1",
    "kind": "clarify",
    "questions": [
      "Which city in Texas should we target?"
    ],
    "plan": null,
    "response_schema": {
      "type": "object",
      "properties": {
        "answers": {
          "type": "array"
        }
      }
    }
  }
}
```

### `interrupt.resolved`
```json
{
  "seq": 15,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "interrupt.resolved",
  "data": {
    "interrupt_id": "int-1"
  }
}
```

### `artifact.updated`
```json
{
  "seq": 16,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "artifact.updated",
  "data": {
    "artifact": "stats",
    "version": 1,
    "data": {
      "total_fetched": 99,
      "total_relevant": 73
    }
  }
}
```

### `brief.ready`
```json
{
  "seq": 17,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "brief.ready",
  "data": {
    "brief_url": "/api/runs/11111111-1111-1111-1111-111111111111/brief?format=json",
    "summary": "Strong demand in Bangalore with 73 relevant openings."
  }
}
```

### `warning`
```json
{
  "seq": 18,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "warning",
  "data": {
    "code": "batch_partial_failure",
    "message": "1 of 3 batches failed; fell back to deterministic extraction.",
    "node": "merge_analysis"
  }
}
```

### `error`
```json
{
  "seq": 19,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "error",
  "data": {
    "code": "upstream_unavailable",
    "user_message": "Job search API temporarily unavailable.",
    "retryable": true
  }
}
```

### `usage`
```json
{
  "seq": 20,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "usage",
  "data": {
    "tokens_in": 1250,
    "tokens_out": 420,
    "api_calls": 3,
    "cost_estimate": null
  }
}
```

### `run.completed`
```json
{
  "seq": 21,
  "run_id": "11111111-1111-1111-1111-111111111111",
  "ts": "2026-12-12T10:15:03.412000Z",
  "type": "run.completed",
  "data": {
    "status": "completed",
    "duration_ms": 4120.5
  }
}
```

## JSON Schema (`StreamEvent`)
```json
{
  "$defs": {
    "ArtifactUpdatedData": {
      "properties": {
        "artifact": {
          "enum": [
            "stats",
            "brief",
            "plan"
          ],
          "title": "Artifact",
          "type": "string"
        },
        "version": {
          "default": 1,
          "title": "Version",
          "type": "integer"
        },
        "data": {
          "additionalProperties": true,
          "title": "Data",
          "type": "object"
        }
      },
      "required": [
        "artifact"
      ],
      "title": "ArtifactUpdatedData",
      "type": "object"
    },
    "ArtifactUpdatedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "artifact.updated",
          "default": "artifact.updated",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/ArtifactUpdatedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "ArtifactUpdatedEvent",
      "type": "object"
    },
    "BatchProgressData": {
      "properties": {
        "stage": {
          "title": "Stage",
          "type": "string"
        },
        "done": {
          "title": "Done",
          "type": "integer"
        },
        "total": {
          "title": "Total",
          "type": "integer"
        },
        "failed": {
          "default": 0,
          "title": "Failed",
          "type": "integer"
        },
        "item_label": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Item Label"
        }
      },
      "required": [
        "stage",
        "done",
        "total"
      ],
      "title": "BatchProgressData",
      "type": "object"
    },
    "BatchProgressEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "batch.progress",
          "default": "batch.progress",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/BatchProgressData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "BatchProgressEvent",
      "type": "object"
    },
    "BriefReadyData": {
      "properties": {
        "brief_url": {
          "title": "Brief Url",
          "type": "string"
        },
        "summary": {
          "title": "Summary",
          "type": "string"
        }
      },
      "required": [
        "brief_url",
        "summary"
      ],
      "title": "BriefReadyData",
      "type": "object"
    },
    "BriefReadyEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "brief.ready",
          "default": "brief.ready",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/BriefReadyData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "BriefReadyEvent",
      "type": "object"
    },
    "ErrorData": {
      "properties": {
        "code": {
          "title": "Code",
          "type": "string"
        },
        "user_message": {
          "title": "User Message",
          "type": "string"
        },
        "retryable": {
          "default": false,
          "title": "Retryable",
          "type": "boolean"
        }
      },
      "required": [
        "code",
        "user_message"
      ],
      "title": "ErrorData",
      "type": "object"
    },
    "ErrorEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "error",
          "default": "error",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/ErrorData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "ErrorEvent",
      "type": "object"
    },
    "InterruptRequestedData": {
      "properties": {
        "interrupt_id": {
          "title": "Interrupt Id",
          "type": "string"
        },
        "kind": {
          "enum": [
            "clarify",
            "approve_plan"
          ],
          "title": "Kind",
          "type": "string"
        },
        "questions": {
          "items": {
            "type": "string"
          },
          "title": "Questions",
          "type": "array"
        },
        "plan": {
          "anyOf": [
            {
              "additionalProperties": true,
              "type": "object"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Plan"
        },
        "response_schema": {
          "additionalProperties": true,
          "title": "Response Schema",
          "type": "object"
        }
      },
      "required": [
        "interrupt_id",
        "kind"
      ],
      "title": "InterruptRequestedData",
      "type": "object"
    },
    "InterruptRequestedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "interrupt.requested",
          "default": "interrupt.requested",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/InterruptRequestedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "InterruptRequestedEvent",
      "type": "object"
    },
    "InterruptResolvedData": {
      "properties": {
        "interrupt_id": {
          "title": "Interrupt Id",
          "type": "string"
        }
      },
      "required": [
        "interrupt_id"
      ],
      "title": "InterruptResolvedData",
      "type": "object"
    },
    "InterruptResolvedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "interrupt.resolved",
          "default": "interrupt.resolved",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/InterruptResolvedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "InterruptResolvedEvent",
      "type": "object"
    },
    "MessageCompletedData": {
      "properties": {
        "message_id": {
          "title": "Message Id",
          "type": "string"
        },
        "channel": {
          "default": "assistant",
          "title": "Channel",
          "type": "string"
        },
        "text": {
          "title": "Text",
          "type": "string"
        }
      },
      "required": [
        "message_id",
        "text"
      ],
      "title": "MessageCompletedData",
      "type": "object"
    },
    "MessageCompletedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "message.completed",
          "default": "message.completed",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/MessageCompletedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "MessageCompletedEvent",
      "type": "object"
    },
    "MessageDeltaData": {
      "properties": {
        "message_id": {
          "title": "Message Id",
          "type": "string"
        },
        "channel": {
          "default": "assistant",
          "title": "Channel",
          "type": "string"
        },
        "delta": {
          "title": "Delta",
          "type": "string"
        }
      },
      "required": [
        "message_id",
        "delta"
      ],
      "title": "MessageDeltaData",
      "type": "object"
    },
    "MessageDeltaEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "message.delta",
          "default": "message.delta",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/MessageDeltaData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "MessageDeltaEvent",
      "type": "object"
    },
    "MessageStartedData": {
      "properties": {
        "message_id": {
          "title": "Message Id",
          "type": "string"
        },
        "channel": {
          "default": "assistant",
          "title": "Channel",
          "type": "string"
        }
      },
      "required": [
        "message_id"
      ],
      "title": "MessageStartedData",
      "type": "object"
    },
    "MessageStartedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "message.started",
          "default": "message.started",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/MessageStartedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "MessageStartedEvent",
      "type": "object"
    },
    "RunCompletedData": {
      "properties": {
        "status": {
          "enum": [
            "completed",
            "failed",
            "cancelled"
          ],
          "title": "Status",
          "type": "string"
        },
        "duration_ms": {
          "title": "Duration Ms",
          "type": "number"
        }
      },
      "required": [
        "status",
        "duration_ms"
      ],
      "title": "RunCompletedData",
      "type": "object"
    },
    "RunCompletedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "run.completed",
          "default": "run.completed",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/RunCompletedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "RunCompletedEvent",
      "type": "object"
    },
    "RunStatusData": {
      "properties": {
        "status": {
          "enum": [
            "queued",
            "running",
            "awaiting_input",
            "completed",
            "failed",
            "cancelled",
            "interrupted"
          ],
          "title": "Status",
          "type": "string"
        },
        "reason": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Reason"
        }
      },
      "required": [
        "status"
      ],
      "title": "RunStatusData",
      "type": "object"
    },
    "RunStatusEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "run.status",
          "default": "run.status",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/RunStatusData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "RunStatusEvent",
      "type": "object"
    },
    "SearchBroadenedData": {
      "properties": {
        "retry_number": {
          "title": "Retry Number",
          "type": "integer"
        },
        "change": {
          "title": "Change",
          "type": "string"
        }
      },
      "required": [
        "retry_number",
        "change"
      ],
      "title": "SearchBroadenedData",
      "type": "object"
    },
    "SearchBroadenedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "search.broadened",
          "default": "search.broadened",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/SearchBroadenedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "SearchBroadenedEvent",
      "type": "object"
    },
    "StatusTextData": {
      "properties": {
        "text": {
          "title": "Text",
          "type": "string"
        },
        "node": {
          "title": "Node",
          "type": "string"
        }
      },
      "required": [
        "text",
        "node"
      ],
      "title": "StatusTextData",
      "type": "object"
    },
    "StatusTextEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "status.text",
          "default": "status.text",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/StatusTextData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "StatusTextEvent",
      "type": "object"
    },
    "StepCompletedData": {
      "properties": {
        "node": {
          "title": "Node",
          "type": "string"
        },
        "label": {
          "title": "Label",
          "type": "string"
        },
        "index": {
          "title": "Index",
          "type": "integer"
        },
        "summary": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Summary"
        },
        "duration_ms": {
          "anyOf": [
            {
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Duration Ms"
        }
      },
      "required": [
        "node",
        "label",
        "index"
      ],
      "title": "StepCompletedData",
      "type": "object"
    },
    "StepCompletedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "step.completed",
          "default": "step.completed",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/StepCompletedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "StepCompletedEvent",
      "type": "object"
    },
    "StepStartedData": {
      "properties": {
        "node": {
          "title": "Node",
          "type": "string"
        },
        "label": {
          "title": "Label",
          "type": "string"
        },
        "index": {
          "title": "Index",
          "type": "integer"
        }
      },
      "required": [
        "node",
        "label",
        "index"
      ],
      "title": "StepStartedData",
      "type": "object"
    },
    "StepStartedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "step.started",
          "default": "step.started",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/StepStartedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "StepStartedEvent",
      "type": "object"
    },
    "ToolCallCompletedData": {
      "properties": {
        "tool_call_id": {
          "title": "Tool Call Id",
          "type": "string"
        },
        "duration_ms": {
          "title": "Duration Ms",
          "type": "number"
        },
        "attempts": {
          "title": "Attempts",
          "type": "integer"
        },
        "result_summary": {
          "additionalProperties": true,
          "title": "Result Summary",
          "type": "object"
        },
        "artifact_ref": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Artifact Ref"
        }
      },
      "required": [
        "tool_call_id",
        "duration_ms",
        "attempts"
      ],
      "title": "ToolCallCompletedData",
      "type": "object"
    },
    "ToolCallCompletedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "tool.call.completed",
          "default": "tool.call.completed",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/ToolCallCompletedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "ToolCallCompletedEvent",
      "type": "object"
    },
    "ToolCallFailedData": {
      "properties": {
        "tool_call_id": {
          "title": "Tool Call Id",
          "type": "string"
        },
        "error_code": {
          "title": "Error Code",
          "type": "string"
        },
        "message": {
          "title": "Message",
          "type": "string"
        },
        "retryable": {
          "title": "Retryable",
          "type": "boolean"
        },
        "attempts": {
          "title": "Attempts",
          "type": "integer"
        }
      },
      "required": [
        "tool_call_id",
        "error_code",
        "message",
        "retryable",
        "attempts"
      ],
      "title": "ToolCallFailedData",
      "type": "object"
    },
    "ToolCallFailedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "tool.call.failed",
          "default": "tool.call.failed",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/ToolCallFailedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "ToolCallFailedEvent",
      "type": "object"
    },
    "ToolCallProgressData": {
      "properties": {
        "tool_call_id": {
          "title": "Tool Call Id",
          "type": "string"
        },
        "kind": {
          "enum": [
            "page_fetched",
            "retry",
            "rate_limit_wait",
            "cache_hit",
            "circuit_open"
          ],
          "title": "Kind",
          "type": "string"
        },
        "detail": {
          "additionalProperties": true,
          "title": "Detail",
          "type": "object"
        }
      },
      "required": [
        "tool_call_id",
        "kind"
      ],
      "title": "ToolCallProgressData",
      "type": "object"
    },
    "ToolCallProgressEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "tool.call.progress",
          "default": "tool.call.progress",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/ToolCallProgressData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "ToolCallProgressEvent",
      "type": "object"
    },
    "ToolCallStartedData": {
      "properties": {
        "tool_call_id": {
          "title": "Tool Call Id",
          "type": "string"
        },
        "name": {
          "title": "Name",
          "type": "string"
        },
        "label": {
          "title": "Label",
          "type": "string"
        },
        "args": {
          "additionalProperties": true,
          "title": "Args",
          "type": "object"
        },
        "node": {
          "title": "Node",
          "type": "string"
        }
      },
      "required": [
        "tool_call_id",
        "name",
        "label",
        "node"
      ],
      "title": "ToolCallStartedData",
      "type": "object"
    },
    "ToolCallStartedEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "tool.call.started",
          "default": "tool.call.started",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/ToolCallStartedData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "ToolCallStartedEvent",
      "type": "object"
    },
    "UsageData": {
      "properties": {
        "tokens_in": {
          "default": 0,
          "title": "Tokens In",
          "type": "integer"
        },
        "tokens_out": {
          "default": 0,
          "title": "Tokens Out",
          "type": "integer"
        },
        "api_calls": {
          "default": 0,
          "title": "Api Calls",
          "type": "integer"
        },
        "cost_estimate": {
          "anyOf": [
            {
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Cost Estimate"
        }
      },
      "title": "UsageData",
      "type": "object"
    },
    "UsageEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "usage",
          "default": "usage",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/UsageData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "UsageEvent",
      "type": "object"
    },
    "WarningData": {
      "properties": {
        "code": {
          "title": "Code",
          "type": "string"
        },
        "message": {
          "title": "Message",
          "type": "string"
        },
        "node": {
          "title": "Node",
          "type": "string"
        }
      },
      "required": [
        "code",
        "message",
        "node"
      ],
      "title": "WarningData",
      "type": "object"
    },
    "WarningEvent": {
      "properties": {
        "seq": {
          "title": "Seq",
          "type": "integer"
        },
        "run_id": {
          "title": "Run Id",
          "type": "string"
        },
        "ts": {
          "format": "date-time",
          "title": "Ts",
          "type": "string"
        },
        "type": {
          "const": "warning",
          "default": "warning",
          "title": "Type",
          "type": "string"
        },
        "data": {
          "$ref": "#/$defs/WarningData"
        }
      },
      "required": [
        "seq",
        "run_id",
        "data"
      ],
      "title": "WarningEvent",
      "type": "object"
    }
  },
  "discriminator": {
    "mapping": {
      "artifact.updated": "#/$defs/ArtifactUpdatedEvent",
      "batch.progress": "#/$defs/BatchProgressEvent",
      "brief.ready": "#/$defs/BriefReadyEvent",
      "error": "#/$defs/ErrorEvent",
      "interrupt.requested": "#/$defs/InterruptRequestedEvent",
      "interrupt.resolved": "#/$defs/InterruptResolvedEvent",
      "message.completed": "#/$defs/MessageCompletedEvent",
      "message.delta": "#/$defs/MessageDeltaEvent",
      "message.started": "#/$defs/MessageStartedEvent",
      "run.completed": "#/$defs/RunCompletedEvent",
      "run.status": "#/$defs/RunStatusEvent",
      "search.broadened": "#/$defs/SearchBroadenedEvent",
      "status.text": "#/$defs/StatusTextEvent",
      "step.completed": "#/$defs/StepCompletedEvent",
      "step.started": "#/$defs/StepStartedEvent",
      "tool.call.completed": "#/$defs/ToolCallCompletedEvent",
      "tool.call.failed": "#/$defs/ToolCallFailedEvent",
      "tool.call.progress": "#/$defs/ToolCallProgressEvent",
      "tool.call.started": "#/$defs/ToolCallStartedEvent",
      "usage": "#/$defs/UsageEvent",
      "warning": "#/$defs/WarningEvent"
    },
    "propertyName": "type"
  },
  "oneOf": [
    {
      "$ref": "#/$defs/RunStatusEvent"
    },
    {
      "$ref": "#/$defs/StepStartedEvent"
    },
    {
      "$ref": "#/$defs/StepCompletedEvent"
    },
    {
      "$ref": "#/$defs/StatusTextEvent"
    },
    {
      "$ref": "#/$defs/MessageStartedEvent"
    },
    {
      "$ref": "#/$defs/MessageDeltaEvent"
    },
    {
      "$ref": "#/$defs/MessageCompletedEvent"
    },
    {
      "$ref": "#/$defs/ToolCallStartedEvent"
    },
    {
      "$ref": "#/$defs/ToolCallProgressEvent"
    },
    {
      "$ref": "#/$defs/ToolCallCompletedEvent"
    },
    {
      "$ref": "#/$defs/ToolCallFailedEvent"
    },
    {
      "$ref": "#/$defs/BatchProgressEvent"
    },
    {
      "$ref": "#/$defs/SearchBroadenedEvent"
    },
    {
      "$ref": "#/$defs/InterruptRequestedEvent"
    },
    {
      "$ref": "#/$defs/InterruptResolvedEvent"
    },
    {
      "$ref": "#/$defs/ArtifactUpdatedEvent"
    },
    {
      "$ref": "#/$defs/BriefReadyEvent"
    },
    {
      "$ref": "#/$defs/WarningEvent"
    },
    {
      "$ref": "#/$defs/ErrorEvent"
    },
    {
      "$ref": "#/$defs/UsageEvent"
    },
    {
      "$ref": "#/$defs/RunCompletedEvent"
    }
  ]
}
```
