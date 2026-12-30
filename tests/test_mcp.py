import io
import json
import unittest

from ai_job_agent.mcp_server import JobAgentTools, handle_message, serve_stdio
from ai_job_agent.memory import AgentMemory

PROFILE = {
    "name": "Sample Candidate",
    "skills": ["Python", "React"],
    "preferred_locations": ["Hyderabad"],
}
JOB = {
    "title": "Python Developer",
    "company": "SampleCo",
    "location": "Hyderabad",
    "required_skills": ["Python", "Docker"],
}


def rpc(method, params=None, request_id=1):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


class McpProtocolTests(unittest.TestCase):
    def setUp(self):
        self.memory = AgentMemory(":memory:")
        self.tools = JobAgentTools(self.memory)

    def tearDown(self):
        self.memory.close()

    def test_initialize_handshake(self):
        response = handle_message(rpc("initialize", {"protocolVersion": "2024-11-05"}), self.tools)
        self.assertEqual(response["id"], 1)
        self.assertEqual(response["result"]["serverInfo"]["name"], "ai-job-agent")
        self.assertIn("tools", response["result"]["capabilities"])

    def test_initialized_notification_gets_no_response(self):
        message = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        self.assertIsNone(handle_message(message, self.tools))

    def test_tools_list_exposes_four_tools_and_no_apply_tool(self):
        response = handle_message(rpc("tools/list"), self.tools)
        names = [tool["name"] for tool in response["result"]["tools"]]
        self.assertEqual(
            names,
            ["score_job", "remember_preference", "list_applications", "recall"],
        )
        for tool in response["result"]["tools"]:
            self.assertIn("inputSchema", tool)

    def test_tools_call_score_job(self):
        response = handle_message(
            rpc("tools/call", {"name": "score_job",
                               "arguments": {"job": JOB, "profile": PROFILE}}),
            self.tools,
        )
        result = response["result"]
        self.assertFalse(result["isError"])
        payload = result["structuredContent"]
        self.assertEqual(payload["matched_skills"], ["python"])
        self.assertEqual(payload["missing_skills"], ["docker"])
        # The scored job was remembered.
        self.assertEqual(len(self.memory.list_scored_jobs()), 1)

    def test_score_job_can_use_stored_profile(self):
        self.tools.call("remember_preference", {"key": "profile", "value": PROFILE})
        payload = self.tools.call("score_job", {"job": JOB})
        self.assertIn("score", payload)

    def test_remember_and_recall_round_trip(self):
        self.tools.call(
            "remember_preference", {"key": "target", "value": "Hyderabad roles"}
        )
        recalled = self.tools.call("recall", {"query": "hyderabad"})
        self.assertEqual(recalled["preferences"]["target"], "Hyderabad roles")

    def test_list_applications_starts_empty(self):
        payload = self.tools.call("list_applications", {})
        self.assertEqual(payload, {"applications": []})

    def test_unknown_tool_is_tool_error_not_crash(self):
        response = handle_message(
            rpc("tools/call", {"name": "apply_now", "arguments": {}}), self.tools
        )
        self.assertTrue(response["result"]["isError"])

    def test_unknown_method_is_jsonrpc_error(self):
        response = handle_message(rpc("resources/list"), self.tools)
        self.assertEqual(response["error"]["code"], -32601)

    def test_stdio_framing_round_trip_and_parse_error(self):
        requests = "\n".join(
            [
                json.dumps(rpc("initialize", {}, 1)),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps(rpc("tools/list", {}, 2)),
                "this is not json",
                json.dumps(rpc("ping", {}, 3)),
            ]
        ) + "\n"
        stdout = io.StringIO()
        serve_stdio(self.memory, stdin=io.StringIO(requests), stdout=stdout)
        responses = [json.loads(line) for line in stdout.getvalue().splitlines()]
        # initialize, tools/list, parse error, ping — notification unanswered.
        self.assertEqual(len(responses), 4)
        self.assertEqual(responses[0]["id"], 1)
        self.assertEqual(responses[1]["id"], 2)
        self.assertEqual(responses[2]["error"]["code"], -32700)
        self.assertEqual(responses[3]["id"], 3)


if __name__ == "__main__":
    unittest.main()
