#include "cymcp_gateway.hpp"
#include <iostream>

using namespace cymcp;
namespace {
void check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
template<class F> void rejected(F fn, const std::string& code) {
    try { fn(); } catch (const Error& e) { check(e.code == code, e.what()); return; }
    throw std::runtime_error("Expected a rejected call");
}

void exercise(bool code_mode) {
    auto source = std::make_shared<Registry>(Policy([](const CallContext& c, const std::string& name, const Json&) {
        return c.principal == "reader" && name == "shader.write" ? Decision::deny : Decision::allow;
    }));
    std::atomic_int calls{0};
    const Json empty = {{"type", "object"}, {"additionalProperties", false}};
    source->add({"shader.write", "Write once and return diagnostics", empty, Json::object(), false,
        [&](const Json&, const CallContext& c) {
            c.cancellation.check(); ++calls;
            return "before\nERROR one\nafter\nERROR two\ntail\nERROR three\n";
        }});
    source->add({"functions.query", "Find HLSL duplicate functions", empty, {{"type", "object"}}, true,
        [](const Json&, const CallContext&) { return Json{{"names", {"first", "second"}}}; }});
    auto resources = std::make_shared<ResourceRegistry>(Policy::allow_all());
    ToolGatewayOptions options;
    options.page_size = 1;
    options.documentation = {{"ai", "Agent guide", "cysf://guide/ai", "ai", "markdown"},
                             {"manual", "Manual", "https://example.invalid/manual.pdf", "app", "pdf"}};
    auto tools = cysf::gateway(source, options, resources, code_mode);
    check(tools->size() == (code_mode ? 6u : 5u), "Compact bootstrap");
    auto categories = tools->invoke("cy_tools_search", {{"view", "categories"}});
    check(categories.at("total_categories") == 2 && categories.at("total_functions") == 2, "Category totals");
    auto next = tools->invoke("cy_tools_search", {{"view", "categories"}, {"cursor", categories.at("nextCursor")}});
    check(next.at("categories").size() == 1, "Category pagination");
    check(tools->invoke("cy_tools_search", {{"category", "functions"}, {"query", "duplicate"}})
              .at("tools").at(0).at("name") == "functions.query", "Description search in category");
    check(tools->invoke("cy_tools_describe", {{"name", "functions.query"}}).contains("inputSchema"), "Schema discovery");
    check(tools->invoke("cy_tools_search", {{"view", "documentation"}, {"kind", "ai"}})
              .at("documentation").at(0).at("readable") == false, "Index does not fetch links");
    CallContext owner;
    owner.principal = "owner";
    Json grep = {{"text", "error"}, {"ignore_case", true}, {"limit", 1}, {"context_lines", 1}};
    auto page = tools->invoke("cy_tools_call", {{"name", "shader.write"}, {"grep", grep}}, owner);
    check(calls == 1 && page.at("matches").size() == 1, "Filter invokes once");
    check(page.at("matches").at(0).at("before").size() == 1, "Grep context");
    auto query = grep;
    query["uri"] = page.at("resource").at("uri");
    int matches = 1;
    while (!page.at("complete").get<bool>()) {
        query["cursor"] = page.at("nextCursor");
        page = tools->invoke("cy_resources_grep", query, owner);
        matches += static_cast<int>(page.at("matches").size());
    }
    check(matches == 3 && calls == 1, "Page retained result without replay");
    auto reader = owner;
    reader.principal = "reader";
    rejected([&] { tools->invoke("cy_tools_call", {{"name", "shader.write"}}, reader); }, "AccessDenied");
    rejected([&] { tools->invoke("cy_resources_read", {{"uri", query.at("uri")}}, reader); }, "ResourceNotFound");
    rejected([&] { tools->invoke("cy_tools_call", {{"name", "shader.write"}, {"grep", {{"text", ""}}}}, owner); }, "InvalidParameters");
    check(calls == 1, "Invalid grep cannot execute a write");
    auto cancelled = owner;
    cancelled.cancellation = Cancellation{};
    cancelled.cancellation.cancel();
    rejected([&] { tools->invoke("cy_tools_call", {{"name", "shader.write"}}, cancelled); }, "Cancelled");
    // Independent VMs/gateways may be called concurrently; native handlers remain sequential per VM.
    std::vector<std::future<Json>> concurrent;
    for (int i = 0; i < 8; ++i)
        concurrent.push_back(std::async(std::launch::async, [tools, code_mode] {
            return code_mode ? tools->invoke("cy_tools_execute", {{"code",
                "const a = await tools.call('functions.query', {}); "
                "const b = await tools.call('functions.query', {}); return [a.names[0], b.names[1]];"}})
                : tools->invoke("cy_tools_call", {{"name", "functions.query"}});
        }));
    for (auto& pending : concurrent) {
        auto result = pending.get();
        check(code_mode ? result.at("calls") == 2 : result.contains("names"), "Concurrent gateway execution");
    }
    if (code_mode) {
        auto result = tools->invoke("cy_tools_execute", {{"code",
            "const p = await tools.call('shader.write', {}, {grep:{text:'ERROR',limit:1,context_lines:1}}); "
            "return {line:p.matches[0].line, runtime:[typeof process,typeof require,typeof fetch]};"}}, owner);
        check(result.at("calls") == 1 && calls == 2, "Code Mode native grep");
        check(result.at("result").at("runtime") == Json({"undefined", "undefined", "undefined"}), "No external JS runtime");
        auto denied = tools->invoke("cy_tools_execute", {{"code",
            "try { await tools.call('shader.write', {}); } catch (e) { return e.code; }"}}, reader);
        check(denied.at("result") == "AccessDenied" && calls == 2, "Code Mode preserves host policy");
    }
}

void lazy_document() {
    auto path = std::filesystem::temp_directory_path() / ("cysf-guide-" + random_token(16) + ".md");
    { std::ofstream file(path); file << "Guide snapshot"; }
    auto resources = std::make_shared<ResourceRegistry>(Policy::allow_all());
    cysf::add_document(*resources, {{"path", path_utf8(path)}, {"uri", "cysf://guide/ai"}, {"name", "ai"}},
                       std::chrono::milliseconds(0));
    auto source = std::make_shared<Registry>(Policy::allow_all());
    ToolGatewayOptions options;
    options.documentation = {{"ai", "Guide", "cysf://guide/ai", "ai", "markdown"}};
    auto tools = cysf::gateway(source, options, resources, false);
    check(tools->invoke("cy_tools_search", {{"view", "documentation"}})
              .at("documentation").at(0).at("readable") == true, "Registered guide readable");
    std::filesystem::remove(path);
    // Listing succeeded without opening or retaining the document body.
    bool failed = false;
    try { resources->read("cysf://guide/ai"); } catch (const std::exception&) { failed = true; }
    check(failed, "No document body loaded at startup");
}
}

int main() {
    try {
        exercise(false);
#ifdef CYMCP_HAS_CODE_MODE
        exercise(true);
#else
        auto source = std::make_shared<Registry>(Policy::allow_all());
        auto resources = std::make_shared<ResourceRegistry>(Policy::allow_all());
        rejected([&] { cysf::gateway(source, {}, resources, true); }, "Unsupported");
#endif
        lazy_document();
        std::cout << "Gateway discovery, categories, documentation, grep, policies, cancellation and concurrency passed\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
