import textwrap

import pytest

from continuum.models import SkillSpec
from continuum.skill_lint import lint
from continuum.skills import coerce_params, format_effect, format_verify, load_spec, save_version

SAMPLE = """\
async def run(ctx, permit_id: str, months: int):
    ctx.step("sign in")
    await ctx.goto("/login")
    await ctx.fill("Email", ctx.secret("demo-city-permits.email"))
    await ctx.fill("Password", ctx.secret("demo-city-permits.password"))
    await ctx.click(role="button", name="Sign in")
    await ctx.expect(text=permit_id)
    ctx.step("start renewal")
    await ctx.click(role="link", name=f"Renew {permit_id}")
    await ctx.choose("Duration", f"{months} months")
    await ctx.check("Priority mailing", False)
    await ctx.expect(text="Total")
    return await ctx.commit(EFFECT, role="button", name="Pay and renew", verify=VERIFY)
"""
PARAMS = ["permit_id", "months"]
SOURCE = {"permit_id": "P-1001", "months": 3}


def test_parameterized_skill_with_secrets_passes():
    assert lint(SAMPLE, params=PARAMS, source_param_values=SOURCE) == []


@pytest.mark.parametrize(
    "statement",
    [
        "import os",
        "await ctx.__class__()",
        "await other.click()",
        'await ctx.fill("Permit", "P-1001")',
        'await ctx.fill("Duration", str(3))',
        'await ctx.fill("Permit", "Use P-1001")',
        'await ctx.commit(EFFECT, name="Pay", verify=VERIFY)',
        'await ctx.fill("Password", ctx.secret("a").__class__)',
        'await ctx.fill("Password", ctx.session.secrets)',
        'await ctx.fill("Value", ctx)',
        'await ctx.fill("Value", readback.secret)',
        'await ctx.fill("Value", f"{months:{months}}")',
        "return None",
    ],
)
def test_unsafe_or_unparameterized_skill_is_rejected(statement):
    code = SAMPLE.replace('    ctx.step("start renewal")', textwrap.indent(statement, "    "))
    assert lint(code, params=PARAMS, source_param_values=SOURCE)


def test_read_only_skill_can_return_grounded_value_and_use_parameter_loop():
    code = """\
async def run(ctx, permit_ids):
    for permit_id in permit_ids:
        await ctx.expect(text=permit_id)
    value = await ctx.read({"status": "string"}, "permit status")
    return value.status
"""
    assert lint(code, params=["permit_ids"], read_only=True) == []
    assert lint(code, params=["permit_ids"])


def test_versioned_skill_files_and_templates(local_settings):
    spec = SkillSpec(
        name="permit_renewal",
        version=2,
        site="demo-city-permits",
        trigger="renew a permit",
        params={
            "type": "object",
            "required": PARAMS,
            "properties": {"permit_id": {"type": "string"}, "months": {"type": "integer"}},
        },
        effect_template={
            "site": "demo-city-permits",
            "object": "permit",
            "object_id": "{permit_id}",
            "action": "renew",
        },
        verify={
            "goto": "/permits/{permit_id}",
            "expect_text": ["{permit_id}"],
            "confirmation_regex": "CONF-[A-Z0-9]{6}",
        },
    )
    code_path, code_sha = save_version(spec, SAMPLE)
    assert code_path.endswith("v2.py")
    assert len(code_sha) == 64
    assert load_spec(spec.name, 2) == spec
    params = coerce_params(spec, {"permit_id": "P-1002", "months": "6"})
    assert params == {"permit_id": "P-1002", "months": 6}
    assert format_effect(spec, params).object_id == "P-1002"
    verify = format_verify(spec, params)
    assert verify.goto == "/permits/P-1002"
    assert verify.confirmation_regex == "CONF-[A-Z0-9]{6}"
    with pytest.raises(ValueError):
        coerce_params(spec, {"permit_id": "P-1002"})


async def test_execute_re_lints_skill_before_running(local_settings):
    from types import SimpleNamespace

    from continuum.errors import LintError
    from continuum.skills import execute

    spec = SkillSpec(
        name="read_permit",
        site="demo-city-permits",
        trigger="get the permit status",
        read_only=True,
        verify={"goto": "/permits/P-1001"},
    )
    path, _ = save_version(
        spec,
        """\
async def run(ctx):
    return await ctx.read({"answer": "string", "quote": "string"}, "permit status")
""",
    )

    async def read(schema, hint):
        assert schema == {"answer": "string", "quote": "string"}
        assert hint == "permit status"
        return {"answer": "Renewed", "quote": "Status: Renewed"}

    ctx = SimpleNamespace(site=SimpleNamespace(key=spec.site), read=read)
    result = await execute(spec.name, 1, ctx, {})
    assert result.read_only and result.answer == "Renewed" and result.quote == "Status: Renewed"

    from pathlib import Path

    Path(path).write_text("import os\nasync def run(ctx):\n    return None\n")
    with pytest.raises(LintError):
        await execute(spec.name, 1, ctx, {})


def test_step_checkpoints_use_first_future_expect_after_action():
    import ast

    from continuum.skills import _step_checkpoints

    tree = ast.parse("""\
async def run(ctx, permit_id, months):
    ctx.step("open permits")
    await ctx.goto("/permits")
    ctx.step("open selected permit")
    await ctx.click(role="link", name=permit_id)
    await ctx.expect(url_contains=f"/permits/{permit_id}")
    await ctx.expect(text="Later check")
    ctx.step("choose duration")
    await ctx.choose("Duration", f"{months} months")
    await ctx.expect(text=f"Duration: {months} months")
""")
    assert _step_checkpoints(tree, {"permit_id": "P-1001", "months": 3}) == {
        "open permits": "url:/permits/P-1001",
        "open selected permit": "url:/permits/P-1001",
        "choose duration": "Duration: 3 months",
    }
