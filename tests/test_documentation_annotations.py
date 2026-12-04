"""Behavioral checks for the bounded Swagger annotation source transformation."""

import pytest

from refinery_ai.documentation_annotations import convert_annotations


def test_converts_newbee_metadata_and_explicit_imports():
    source = """package example;
import io.swagger.annotations.Api;
import io.swagger.annotations.ApiOperation;
import io.swagger.annotations.ApiParam;
import io.swagger.annotations.ApiModelProperty;
@Api(value = "v1", tags = "2.新蜂商城用户操作相关接口")
class Controller {
    @ApiOperation(value = "登录接口", notes = "返回token")
    String login(@ApiParam("用户信息") String user) { return user; }
    @ApiModelProperty("返回码") int result;
}
"""
    converted = convert_annotations(source)
    assert '@Tag(name = "2.新蜂商城用户操作相关接口")' in converted
    assert '@Operation(summary = "登录接口", description = "返回token")' in converted
    assert '@Parameter(description = "用户信息")' in converted
    assert '@Schema(description = "返回码")' in converted
    for target in ("tags.Tag", "Operation", "Parameter", "media.Schema"):
        assert f"import io.swagger.v3.oas.annotations.{target};" in converted
    assert "import io.swagger.annotations." not in converted
    assert "String user) { return user; }" in converted
    assert convert_annotations(converted) == converted


def test_wildcard_import_multiple_tags_and_balanced_literal_punctuation():
    source = r"""import io.swagger.annotations.*;
@Api(value = "ignored", tags = {"Orders", "用户"})
class Controller {
    @ApiOperation(value = "上传(图片)", notes = "file Name \"file\", = {x}")
    String upload(@ApiParam(value = "\u7528户") String user) { return user; }
}"""
    converted = convert_annotations(source)
    assert '@Tags({@Tag(name = "Orders"), @Tag(name = "用户")})' in converted
    assert (
        r'@Operation(summary = "上传(图片)", description = "file Name \"file\", = {x}")'
        in converted
    )
    assert r'@Parameter(description = "\u7528户")' in converted
    assert "import io.swagger.annotations." not in converted


@pytest.mark.parametrize(
    "annotation, expected",
    [
        ('@Api("orders")', '@Tag(name = "orders")'),
        ('@Api(value = "/orders")', '@Tag(name = "orders")'),
        ('@Api(value = "orders", tags = {""})', '@Tag(name = "orders")'),
        ('@Api(tags = "orders")', '@Tag(name = "orders")'),
        ('@ApiOperation("Read")', '@Operation(summary = "Read")'),
        (
            '@ApiOperation(value = "Read", notes = "")',
            '@Operation(summary = "Read", description = "")',
        ),
        ('@ApiParam(value = "订单号")', '@Parameter(description = "订单号")'),
        ('@ApiModelProperty(value = "返回码")', '@Schema(description = "返回码")'),
    ],
)
def test_supported_literal_shapes(annotation, expected):
    assert expected in convert_annotations(
        f"import io.swagger.annotations.*;\n{annotation}\nclass C {{}}"
    )


def test_preserves_comments_strings_text_blocks_and_unrelated_annotations():
    untouched = r'''// @ApiOperation(value = "not code")
/* import io.swagger.annotations.ApiResponse; */
class Other {
  String s = "@ApiParam(\"not code\")";
  String block = """
    @ApiOperation("not code")
    import io.swagger.annotations.ApiResponse;
    """;
  @example.Api("custom") void custom() {}
}'''
    source = 'import io.swagger.annotations.ApiOperation;\n@ApiOperation("Real")\n' + untouched
    converted = convert_annotations(source)
    assert untouched in converted
    assert '@Operation(summary = "Real")' in converted


def test_comments_inside_annotation_survive():
    source = """import io.swagger.annotations.ApiOperation;
@ApiOperation(/* summary */ value = "Read", // detail
 notes = "返回token") class C {}"""
    converted = convert_annotations(source)
    assert "/* summary */" in converted
    assert "// detail\n" in converted
    assert 'summary = "Read"' in converted
    assert 'description = "返回token"' in converted


def test_fully_qualified_legacy_annotation():
    converted = convert_annotations('@io.swagger.annotations.ApiParam("参数") class C {}')
    assert '@Parameter(description = "参数")' in converted
    assert "import io.swagger.v3.oas.annotations.Parameter;" in converted


def test_unrelated_api_annotation_without_legacy_import_is_untouched():
    source = 'import example.Api;\n@Api("custom") class C {}'
    assert convert_annotations(source) == source


@pytest.mark.parametrize(
    "annotation",
    [
        '@ApiOperation(value = "Read", hidden = true)',
        '@ApiParam(value = "ID", required = true)',
        '@ApiModelProperty(value = "ID", example = "123")',
        '@Api(value = "users", authorizations = {@Authorization("oauth")})',
        '@ApiResponse(code = 200, message = "OK")',
        '@Authorization("oauth")',
        "@ApiOperation(value = LABEL)",
        '@ApiOperation(value = "Read" + "more")',
        '@ApiOperation(value = "Read", value = "Write")',
        '@ApiOperation(value = nested("Read"))',
        '@ApiOperation(value = "Read"',
        '@Api(tags = {"one", TAG})',
        "@Api",
    ],
)
def test_unsupported_shapes_fail_without_dropping_information(annotation):
    with pytest.raises(ValueError, match=r"Unsupported|Unclosed"):
        convert_annotations(f"import io.swagger.annotations.*;\n{annotation}\nclass C {{}}")


@pytest.mark.parametrize(
    "other",
    [
        "import other.Operation;",
        "class Operation {}",
        "import other.ApiOperation;",
        "@interface ApiOperation {}",
    ],
)
def test_import_and_local_name_collisions_are_rejected(other):
    source = (
        f'import io.swagger.annotations.ApiOperation;\n{other}\n@ApiOperation("Read") class C {{}}'
    )
    with pytest.raises(ValueError, match=r"collision|ambiguous"):
        convert_annotations(source)


def test_unknown_explicit_legacy_import_is_rejected_even_if_unused():
    with pytest.raises(ValueError, match="Unsupported"):
        convert_annotations("import io.swagger.annotations.ApiResponses;\nclass C {}")


def test_existing_matching_openapi_import_is_reused():
    source = """import io.swagger.annotations.ApiOperation;
import io.swagger.v3.oas.annotations.Operation;
@ApiOperation("Read") class C {}"""
    converted = convert_annotations(source)
    assert converted.count("import io.swagger.v3.oas.annotations.Operation;") == 1


@pytest.mark.parametrize(
    "annotation", ['@ApiUnknown("metadata")', '@ApiOperation(value = "\\u0022")']
)
def test_unknown_wildcard_names_and_structural_unicode_are_rejected(annotation):
    with pytest.raises(ValueError, match="Unsupported"):
        convert_annotations(f"import io.swagger.annotations.*;\n{annotation} class C {{}}")


def test_unicode_escaped_annotation_name_is_rejected_before_removing_its_import():
    source = r"""import io.swagger.annotations.ApiOperation;
@\u0041piOperation("Read") class C {}"""
    with pytest.raises(ValueError, match="Unsupported"):
        convert_annotations(source)


def test_unicode_comment_escape_cannot_hide_legacy_annotation():
    source = r"""import io.swagger.annotations.*;
// annotation follows\u000a@ApiOperation("Read")
class C {}"""
    with pytest.raises(ValueError, match="Unsupported"):
        convert_annotations(source)


@pytest.mark.parametrize(
    "annotation", ['@BasicAuthDefinition(key = "basic")', "@OAuth2Definition()"]
)
def test_unsupported_wildcard_security_annotations_are_rejected(annotation):
    with pytest.raises(ValueError, match="Unsupported"):
        convert_annotations(f"import io.swagger.annotations.*;\n{annotation} class C {{}}")


@pytest.mark.parametrize("value", [r'"\u002forders"', r'"\057orders"', r'"\57orders"'])
def test_escaped_slash_obeys_legacy_api_value_tag_semantics(value):
    source = f"import io.swagger.annotations.Api;\n@Api({value}) class C {{}}"
    assert '@Tag(name = "orders")' in convert_annotations(source)


@pytest.mark.parametrize(
    "annotations",
    [
        '@RequestBody @ApiParam("用户信息")',
        '@ApiParam(value = "用户信息") @RequestBody',
        '@RequestBody(required = false) @Valid final @ApiParam("用户信息")',
        '@ApiParam("用户信息") @Valid @RequestBody(required = true)',
    ],
)
@pytest.mark.parametrize(
    "spring_import",
    [
        "import org.springframework.web.bind.annotation.RequestBody;",
        "import org.springframework.web.bind.annotation.*;",
    ],
)
def test_body_parameter_description_uses_openapi_request_body(annotations, spring_import):
    source = f"""import io.swagger.annotations.ApiParam;
{spring_import}
class Controller {{
    String update({annotations} User user) {{ return "ok"; }}
}}"""
    converted = convert_annotations(source)
    assert (
        '@io.swagger.v3.oas.annotations.parameters.RequestBody(description = "用户信息")'
        in converted
    )
    assert "@Parameter(" not in converted
    assert spring_import in converted
    assert convert_annotations(converted) == converted


def test_fully_qualified_spring_body_annotation_preserves_body_description():
    source = """import io.swagger.annotations.ApiParam;
class Controller {
    void update(@ApiParam("订单参数")
        @org.springframework.web.bind.annotation.RequestBody User user) {}
}"""
    assert (
        '@io.swagger.v3.oas.annotations.parameters.RequestBody(description = "订单参数")'
        in convert_annotations(source)
    )


def test_other_parameter_body_annotation_does_not_change_query_description():
    source = """import io.swagger.annotations.ApiParam;
import org.springframework.web.bind.annotation.*;
class Controller {
    void update(@RequestBody User user, @ApiParam("查询") @RequestParam String query) {}
}"""
    assert '@Parameter(description = "查询")' in convert_annotations(source)
    assert "io.swagger.v3.oas.annotations.parameters.RequestBody" not in convert_annotations(source)


def test_custom_request_body_annotation_does_not_change_parameter_kind():
    source = """import io.swagger.annotations.ApiParam;
import example.RequestBody;
import org.springframework.web.bind.annotation.*;
class Controller {
    void update(@RequestBody @ApiParam("查询") User user) {}
}"""
    assert '@Parameter(description = "查询")' in convert_annotations(source)
