#include <cymcp/ai.hpp>
#include <cymcp/changes.hpp>
#include <cymcp/content.hpp>
#include <cymcp/mcp.hpp>
#include <cymcp/performance.hpp>
#include "cymcp_gateway.hpp"
#if CYMCP_INSIGHT_ENABLED
#include <CyInsightLib/CyInsight.hpp>
#endif
#include <algorithm>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <limits>

using namespace cymcp;
using Callback = void (*)(const char*, const char*, const char*, const CallContext*, std::string*);
using EventCallback = void (*)(const char*, const char*);
#ifdef _WIN32
#define CYSF_EXPORT extern "C" __declspec(dllexport)
#else
#define CYSF_EXPORT extern "C" __attribute__((visibility("default")))
#endif

namespace {
constexpr auto mcp_server_name = "CyShaderForge";

Json error(const std::string& code, const std::string& message) {
    return {{"error", {{"code", code}, {"message", redact_error_message(message)}}}};
}

template<class Function> char* reply(Function function) noexcept {
    std::string result;
    try {
        result = Json{{"result", function()}}.dump(-1, ' ', false, Json::error_handler_t::replace);
    } catch (const Error& e) {
        result = error(e.code, e.what()).dump(-1, ' ', false, Json::error_handler_t::replace);
    } catch (const std::exception& e) {
        result = error("ConfigurationError", e.what()).dump(-1, ' ', false, Json::error_handler_t::replace);
    } catch (...) {
        result = R"({"error":{"code":"InternalError","message":"Native bridge failed"}})";
    }
    auto* output = static_cast<char*>(std::malloc(result.size() + 1));
    if (output)
        std::memcpy(output, result.c_str(), result.size() + 1);
    return output;
}

Json host_call(Callback callback, const std::string& name, const Json& args, const CallContext& context) {
    CYMCP_INSIGHT_SCOPE("CyShaderForge/Host/Call");
    std::string response;
    const auto& role = context.principal == "chat" ? context.transport_scope : context.principal;
    callback(name.c_str(), args.dump().c_str(), role.c_str(), &context, &response);
    if (response.empty())
        throw Error("InternalError", "Application handler did not return a response");
    auto value = Json::parse(response);
    if (value.contains("error")) {
        const auto& e = value.at("error");
        throw Error(e.at("code").get<std::string>(), e.at("message").get<std::string>());
    }
    return value.at("result");
}

struct Bridge {
    Callback callback;
    std::shared_ptr<Registry> operations = std::make_shared<Registry>(Policy::allow_all());
    std::shared_ptr<Registry> native_operations = std::make_shared<Registry>(Policy::allow_all());
    std::shared_ptr<Registry> catalogue = std::make_shared<Registry>(Policy::allow_all());
    Registry mcp_operations{Policy::allow_all()};
    std::shared_ptr<ResourceRegistry> resources;
    std::shared_ptr<ChangeFeed> changes;
    std::shared_ptr<PerformanceMonitor> performance;
    ToolGatewayOptions discovery_options;
    std::shared_ptr<const Registry> tools;
    bool code_mode;
    std::unique_ptr<McpServer> mcp;
    std::unique_ptr<LocalHttpServer> server;
    std::chrono::milliseconds cache_ttl;
    std::mutex workspace_mutex;
    std::uint64_t workspace_version = 0;

    Bridge(const Json& config, Callback invoke)
        : callback(invoke), code_mode(config.value("code_mode", false)),
          cache_ttl(config.at("cache_ttl_ms").get<int>()) {
        CYMCP_INSIGHT_SCOPE("CyShaderForge/Bridge/Open");
        ResourceOptions settings;
        settings.result_ttl = std::chrono::milliseconds(config.at("result_ttl_ms").get<int>());
        settings.max_disk_bytes = config.at("result_disk_bytes").get<std::size_t>();
        settings.chunk_bytes = config.at("chunk_bytes").get<std::size_t>();
        settings.spool_threshold = config.at("spool_threshold").get<std::size_t>();
        if (!config.at("spool").get<std::string>().empty())
            settings.disk_directory = std::filesystem::u8path(config.at("spool").get<std::string>());
        resources = std::make_shared<ResourceRegistry>(Policy::allow_all(), settings);
        if (config.at("notifications").get<bool>()) {
            changes = std::make_shared<ChangeFeed>();
            operations->set_change_feed(changes);
            native_operations->set_change_feed(changes);
            catalogue->set_change_feed(changes);
            mcp_operations.set_change_feed(changes);
            resources->set_change_feed(changes);
        }
        if (!config.at("metrics").get<std::string>().empty()) {
            PerformanceOptions options;
            options.jsonl_file = std::filesystem::u8path(config.at("metrics").get<std::string>());
            performance = std::make_shared<PerformanceMonitor>(options);
            operations->set_performance_monitor(performance);
            native_operations->set_performance_monitor(performance);
            catalogue->set_performance_monitor(performance);
            mcp_operations.set_performance_monitor(performance);
        }
        for (const auto& row : config.at("operations")) {
            Operation operation;
            operation.name = row.at("name").get<std::string>();
            operation.description = row.at("description").get<std::string>();
            operation.input_schema = row.at("input");
            operation.output_schema = row.at("output");
            operation.read_only = row.at("read_only").get<bool>();
            auto name = operation.name;
            operation.handler = [invoke, name](const Json& args, const CallContext& context) {
                return host_call(invoke, name, args, context);
            };
            if (row.at("business").get<bool>()) {
                operations->add(operation);
                operation.handler = [target = operations, name](const Json& args, const CallContext& context) {
                    return target->invoke(name, args, context);
                };
            }
            native_operations->add(operation);
            mcp_operations.add(operation);
            operation.name = row.at("discovery_name").get<std::string>();
            operation.handler = [target = native_operations, name](const Json& args, const CallContext& context) {
                return target->invoke(name, args, context);
            };
            catalogue->add(std::move(operation));
        }
        for (const auto& document : config.at("documents"))
            cysf::add_document(*resources, document, cache_ttl);
        publish_workspace();
        discovery_options = cysf::gateway_options(config);
        tools = cysf::gateway(catalogue, discovery_options, resources, code_mode);
        for (const auto& row : tools->describe()) {
            const auto name = row.at("name").get<std::string>();
            mcp_operations.add({name, row.at("description").get<std::string>(), row.at("inputSchema"),
                row.value("outputSchema", Json::object()), row.at("annotations").value("readOnlyHint", false),
                [target = tools, name](const Json& args, const CallContext& context) {
                    return target->invoke(name, args, context);
                }});
        }
        McpServerOptions options;
        options.page_size = 256;
        options.resources = resources;
        options.changes = changes;
        options.performance = performance;
        options.cache_ttl = cache_ttl;
        mcp = std::make_unique<McpServer>(config.value("deferred_tools", true) ? *tools : mcp_operations,
                                        mcp_server_name, options);
    }

    void publish_workspace() {
        std::lock_guard lock(workspace_mutex);
        Resource state;
        state.uri = "cysf://workspace/revision";
        state.name = "Workspace revision";
        state.description = "Changes when the application completes a job that can modify its workspaces";
        state.mime_type = "application/json";
        state.cache_ttl = cache_ttl;
        auto text = Json{{"revision", workspace_version++}}.dump();
        state.size = text.size();
        state.read = [text = std::move(text)](std::size_t offset, std::size_t length, const CallContext&) {
            return text.substr(offset, length);
        };
        if (workspace_version == 1)
            resources->add(std::move(state));
        else
            resources->replace(std::move(state));
    }

    Json request(const Json& args, const CallContext& context, bool remote) {
        CYMCP_INSIGHT_SCOPE("CyShaderForge/Bridge/Request");
        if (args.contains("protocolVersion"))
            return host_call(callback, "$legacy", args, context);
        if (args.contains("jsonrpc"))
            return mcp->handle(args, context);
        (void)remote;
        // Explicit app protocol on /v1; ordinary MCP clients use /mcp.
        return dispatch_app(mcp_operations, args, context);
    }
};

struct Chat {
    Bridge& bridge;
    Json config;
    std::unique_ptr<Conversation> conversation;
    std::unique_ptr<ConversationStore> store;
    std::shared_ptr<const Registry> tools;
    std::mutex cancel_mutex;
    Cancellation cancellation;

    Chat(Bridge& host, Json settings) : bridge(host), config(std::move(settings)) {}

    Json open() {
        CYMCP_INSIGHT_SCOPE("CyShaderForge/Chat/Open");
        auto catalogue = std::make_shared<Registry>(Policy::allow_all());
        const bool use_code = config.value("code_mode", bridge.code_mode);
        const bool deferred = config.at("compact").get<bool>() || use_code ||
                              !bridge.discovery_options.documentation.empty();
        auto source = deferred ? bridge.catalogue : bridge.operations;
        for (const auto& row : source->describe()) {
            const auto name = row.at("name").get<std::string>();
            catalogue->add({name, row.at("description").get<std::string>(), row.at("inputSchema"),
                row.at("outputSchema"), row.at("annotations").value("readOnlyHint", false),
                [target = source, name](const Json& args, const CallContext& context) {
                    return target->invoke(name, args, context);
                }});
        }
        CallContext context;
        context.cancellation = cancellation;
        for (const auto& remote : config.value("remote", Json::array())) {
            const auto prefix = remote.at("prefix").get<std::string>();
            std::shared_ptr<McpClient> client;
            if (remote.contains("url")) {
                client = std::make_shared<McpClient>(remote.at("url").get<std::string>(),
                    remote.value("token", std::string{}));
            } else {
                ProcessOptions process;
                process.executable = std::filesystem::u8path(remote.at("command").get<std::string>());
                process.arguments = remote.at("args").get<std::vector<std::string>>();
                client = std::make_shared<McpClient>(std::move(process));
            }
            client->connect(context.cancellation);
            auto allowed_tools = remote.at("tools");
            if (remote.value("discover", false)) {
                for (const auto& tool : client->list_tools(context.cancellation)) {
                    auto name = tool.at("name").get<std::string>();
                    allowed_tools[name] = tool.value("annotations", Json::object()).value("readOnlyHint", false);
                }
            } else if (!allowed_tools.empty()) {
                client->list_tools(context.cancellation);
            }
            if (remote.value("notifications", false)) {
                try {
                    client->start_notifications({{"toolsListChanged", true}, {"resourcesListChanged", true}},
                                                context.cancellation);
                } catch (const Error& error) {
                    if (error.code == "Cancelled" || error.code == "Timeout")
                        throw;
                }
            }
            for (const auto& [name, permission] : allowed_tools.items()) {
                const auto read_only = permission.get<bool>();
                const auto tool = client->get_tool(name, context.cancellation);
                catalogue->add({prefix + (deferred ? "." : "_") + name,
                    tool.value("description", "Call the configured MCP tool"),
                    tool.at("inputSchema"), Json{{"type", "object"}}, read_only,
                    [client, name, read_only](const Json& args, const CallContext& call) {
                        if (!read_only && call.transport_scope != "chat-write")
                            throw Error("AccessDenied", "Enable changes for this message to call this tool");
                        auto result = client->call_tool(name, args, call.cancellation);
                        if (result.value("isError", false))
                            throw Error("RemoteToolError", result.value("content", Json::array()).dump());
                        return result;
                    }});
            }
            const auto allowed_resources = remote.value("resources", Json::array());
            if (!allowed_resources.empty()) {
                const auto available = client->list_resources(context.cancellation);
                for (const auto& uri : allowed_resources) {
                    if (std::none_of(available.begin(), available.end(), [&](const Json& row) {
                            return row.value("uri", Json()) == uri;
                        }))
                        throw Error("RemoteResourceUnavailable", "An allowed resource is missing from " + prefix);
                }
                catalogue->add({prefix + (deferred ? ".resources_read" : "_resources_read"),
                    "Read an explicitly authorized remote MCP resource",
                    {{"type", "object"},
                     {"properties", {{"uri", {{"type", "string"}, {"enum", allowed_resources}}}}},
                     {"required", {"uri"}}, {"additionalProperties", false}},
                    Json{{"type", "object"}}, true, [client](const Json& args, const CallContext& call) {
                        return client->read_resource(args.at("uri").get<std::string>(), call.cancellation);
                    }});
            }
        }
        tools = catalogue;
        if (deferred)
            tools = cysf::gateway(catalogue, bridge.discovery_options, bridge.resources, use_code);
        ApiOptions provider;
        const auto protocol = config.at("provider").get<std::string>();
        if (protocol == "openai") provider.protocol = ApiProtocol::OpenAIResponses;
        else if (protocol == "anthropic") provider.protocol = ApiProtocol::AnthropicMessages;
        else if (protocol == "openrouter") provider.protocol = ApiProtocol::OpenRouter;
        else if (protocol == "ollama") provider.protocol = ApiProtocol::Ollama;
        else throw Error("InvalidParameters", "Unsupported chat provider");
        provider.base_url = config.at("endpoint").get<std::string>();
        provider.api_key = config.at("key").get<std::string>();
        config.erase("key");
        provider.tools = tools;
        provider.tool_discovery_threshold = std::numeric_limits<std::size_t>::max();
        provider.max_tool_rounds = 12;
        conversation = std::make_unique<Conversation>(std::make_shared<ApiProvider>(std::move(provider)),
            config.at("model").get<std::string>(),
            "You are the CyShaderForge assistant. Use the application's tools for shader work. "
            "When cy_tools_search is available, search categories or descriptions, then load only needed "
            "schemas with cy_tools_describe and invoke cy_tools_call. Names use category.action. "
            "Use view=documentation to discover optional guides, and cy_resources_read for readable links. "
            "Use grep to filter large results; continue via cy_resources_grep with the returned URI, "
            "cursor and identical options without repeating the operation. If cy_tools_execute is available, "
            "chain tools.call in embedded JavaScript and return only useful data. "
            "Use the desktop state/read operations to inspect the open window. Use its run operation to start "
            "a business operation and display its job in the window. Keep draft edits and saves explicit. "
            "Use editor tools when working on a connected live Unreal editor. "
            "Use absolute paths and preserve validation evidence. Ask before replacing existing data.");
        ContextOptions window;
        window.max_bytes = config.at("context_bytes").get<std::size_t>();
        conversation->configure_context(window);
        store = std::make_unique<ConversationStore>(std::filesystem::u8path(config.at("history").get<std::string>()));
        if (config.value("restore", true) &&
            std::filesystem::exists(std::filesystem::u8path(config.at("history").get<std::string>()) / "desktop.json")) {
            conversation->restore(store->load("desktop"), context);
        } else {
            conversation->connect({}, context, config.at("model").get<std::string>().empty());
        }
        return conversation->transcript();
    }

    Json send(const Json& input, bool writes, EventCallback events) {
        CYMCP_INSIGHT_SCOPE("CyShaderForge/Chat/Send");
        CallContext context;
        context.principal = "chat";
        context.transport_scope = writes ? "chat-write" : "chat-read";
        {
            std::lock_guard lock(cancel_mutex);
            context.cancellation = cancellation;
        }
        context.performance = bridge.performance;
        context.events = [events](const Event& event) {
            if (events && (event.type == "TextDelta" || event.type == "ToolStarted" ||
                           event.type == "ToolCompleted" || event.type == "ContextReduced"))
                events(event.type.c_str(), event.type == "ToolCompleted" ? "{}" : event.data.dump().c_str());
        };
        Json content = input.at("text");
        auto file = input.at("attachment").get<std::string>();
        if (!file.empty()) {
            auto path = std::filesystem::u8path(file);
            auto extension = path.extension().string();
            auto mime = extension == ".hlsl" || extension == ".hlsli" || extension == ".usf" ||
                        extension == ".ush" ? "text/plain" : "";
            content = Json::array({text_block(input.at("text").get<std::string>()),
                                   attachment_from_file(path, mime, 4 * 1024 * 1024)});
        }
        try {
            conversation->send(content, context);
        } catch (...) {
            try { store->save("desktop", *conversation); } catch (...) {}
            throw;
        }
        store->save("desktop", *conversation);
        return conversation->transcript();
    }
};
}

CYSF_EXPORT void cysf_set_reply(std::string* destination, const char* data) { *destination = data; }
CYSF_EXPORT void cysf_free(void* value) { std::free(value); }
CYSF_EXPORT char* cysf_trace_open(const char* path, void** output) {
    return reply([&] {
#if CYMCP_INSIGHT_ENABLED
        auto session = std::make_unique<cyi::Session>();
        cyi::Config config;
        config.file = path;
        std::string message;
        if (!session->Start(config, message))
            throw Error("TraceUnavailable", "Application trace could not be started");
        *output = session.release();
        return true;
#else
        (void)path;
        (void)output;
        throw Error("Unsupported", "Rebuild with CYMCP_ENABLE_INSIGHT=ON to capture traces");
        return false;
#endif
    });
}
CYSF_EXPORT void cysf_trace_close(void* session) {
#if CYMCP_INSIGHT_ENABLED
    auto* trace = static_cast<cyi::Session*>(session);
    trace->Stop();
    delete trace;
#else
    (void)session;
#endif
}
CYSF_EXPORT char* cysf_version() {
    return reply([] { return Json{{"version", version}, {"revision", CYSF_CYMCP_REVISION},
#ifdef CYMCP_HAS_CODE_MODE
        {"code_mode", true},
#else
        {"code_mode", false},
#endif
        {"insight", bool(CYMCP_INSIGHT_ENABLED)}}; });
}
CYSF_EXPORT char* cysf_open(const char* config, Callback callback, Bridge** result) {
    return reply([&] { *result = new Bridge(Json::parse(config), callback); return true; });
}
CYSF_EXPORT void cysf_close(Bridge* bridge) { delete bridge; }
CYSF_EXPORT int cysf_cancelled(const CallContext* context) {
    try { context->cancellation.check(); return 0; }
    catch (const Error& error) { return error.code == "Timeout" ? 2 : 1; }
}
CYSF_EXPORT char* cysf_invoke(Bridge* bridge, const char* request, const char* principal) {
    return reply([&] {
        CallContext context;
        context.principal = principal;
        return bridge->request(Json::parse(request), context, false);
    });
}
CYSF_EXPORT char* cysf_stdio(Bridge* bridge) {
    return reply([&] {
#ifdef _WIN32
        _setmode(_fileno(stdin), _O_BINARY);
        _setmode(_fileno(stdout), _O_BINARY);
#endif
        bridge->mcp->serve_stdio(std::cin, std::cout);
        return true;
    });
}
CYSF_EXPORT char* cysf_publish_workspace(Bridge* bridge) {
    return reply([&] { bridge->publish_workspace(); return true; });
}
CYSF_EXPORT char* cysf_listen_profile(Bridge* bridge, const char* profile, const char* token, int port) {
    return reply([&] {
        const std::string_view name(profile);
        LocalAccessProfile selected = LocalAccessProfile::free;
        if (name == "local_controlled") selected = LocalAccessProfile::local_controlled;
        else if (name == "token_only") selected = LocalAccessProfile::token_only;
        else if (name == "protected_access") selected = LocalAccessProfile::protected_access;
        else if (name != "free") throw Error("InvalidParameters", "Unknown local MCP profile");

        const auto access = local_access_settings(selected);
        auto endpoint = [bridge](const Json& request, const CallContext& transport) {
            auto context = transport;
            context.principal = "remote";
            return bridge->request(request, context, true);
        };
        LocalMcpEndpoint mcp_endpoint{
            .name = mcp_server_name,
            .version = version,
            .requires_token = [required = access.require_token] { return required; },
            .handler = [bridge](const Json& request, const CallContext& transport) {
                auto context = transport;
                context.principal = "remote";
                return bridge->mcp->handle(request, context);
            },
        };
        if (access.require_token)
            bridge->server = std::make_unique<LocalHttpServer>(
                token, endpoint, 8, provider_message_limit, std::move(mcp_endpoint));
        else
            bridge->server = std::make_unique<LocalHttpServer>(
                LocalHttpServer::UnauthenticatedLoopback{}, endpoint, 8, provider_message_limit,
                std::move(mcp_endpoint));
        return bridge->server->start(port);
    });
}
CYSF_EXPORT void cysf_stop(Bridge* bridge) {
    bridge->mcp->cancel_all();
    if (bridge->server)
        bridge->server->stop();
}
CYSF_EXPORT char* cysf_chat_new(Bridge* bridge, const char* settings, Chat** result) {
    return reply([&] { *result = new Chat(*bridge, Json::parse(settings)); return true; });
}
CYSF_EXPORT char* cysf_chat_open(Chat* chat) { return reply([&] { return chat->open(); }); }
CYSF_EXPORT char* cysf_chat_send(Chat* chat, const char* content, int writes, EventCallback events) {
    return reply([&] { return chat->send(Json::parse(content), writes != 0, events); });
}
CYSF_EXPORT char* cysf_chat_history(Chat* chat) {
    return reply([&] { return chat->conversation ? chat->conversation->transcript() : Json::array(); });
}
CYSF_EXPORT void cysf_chat_cancel(Chat* chat) {
    std::lock_guard lock(chat->cancel_mutex);
    chat->cancellation.cancel();
}
CYSF_EXPORT void cysf_chat_reset_cancel(Chat* chat) {
    std::lock_guard lock(chat->cancel_mutex);
    chat->cancellation = Cancellation{};
}
CYSF_EXPORT void cysf_chat_close(Chat* chat) { delete chat; }
