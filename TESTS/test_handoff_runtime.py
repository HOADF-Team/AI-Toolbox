    def test_plan_root_input_ref_mismatch_blocks_before_adapter(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["root_input_ref"] = "artifact:trusted-root"
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "task",
            "scenario:task-input", SKILLS_REVISION,
        )
        plan[0]["envelope"]["input_ref"] = "artifact:attacker-selected"
        adapter, calls = self.adapter_for()

        report = execute_with_adapter(contract, plan, adapter)

        self.assertEqual(calls, [])
        self.assertEqual(report["stopped_reason"], "plan_root_input_ref_mismatch")
        self.assertNotEqual(report["status"], "completed")

    def test_expired_approval_blocks_before_adapter_invocation(self) -> None:
