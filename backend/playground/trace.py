"""Trace rendering takes already-computed events; it never runs the graph."""
import json


def dag_dot(tasks):
    lines = ["digraph Plan {", "rankdir=LR;"]
    for task in tasks:
        lines.append(f'{json.dumps(task.task_id)} [label={json.dumps(task.label, ensure_ascii=False)}];')
        for parent in task.depends_on:
            lines.append(f'{json.dumps(parent)} -> {json.dumps(task.task_id)};')
    return "\n".join(lines + ["}"])


def render_trace(st, trace):
    st.subheader("Graph 실행 추적")
    st.dataframe(trace, width="stretch")
