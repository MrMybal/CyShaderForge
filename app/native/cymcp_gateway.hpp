#pragma once

#include <cymcp/resources.hpp>
#include <cymcp/insight.hpp>
#ifdef CYMCP_HAS_CODE_MODE
#include <cymcp/code_mode.hpp>
#endif
#include <fstream>
#include <algorithm>
#include <mutex>

namespace cysf {
// Both transports use the same gateway, registry policies and resource owner.
inline std::shared_ptr<const cymcp::Registry> gateway(
    std::shared_ptr<const cymcp::Registry> operations, const cymcp::ToolGatewayOptions& options,
    const std::shared_ptr<cymcp::ResourceRegistry>& resources, bool code_mode) {
    if (code_mode) {
#ifdef CYMCP_HAS_CODE_MODE
        cymcp::CodeModeOptions code;
        code.gateway = options;
        // Application handlers are deliberately sequential, including Python/UI callbacks.
        code.workers = 1;
        return cymcp::CodeModeGateway(std::move(operations), code, resources).tools();
#else
        throw cymcp::Error("Unsupported", "Rebuild with CYMCP_BUILD_CODE_MODE=ON to enable Code Mode");
#endif
    }
    return cymcp::ToolGateway(std::move(operations), options, resources).tools();
}

// Only explicitly registered host files are readable. Construction and discovery
// inspect metadata; the immutable body is loaded on its first authorized read.
inline void add_document(cymcp::ResourceRegistry& resources, const cymcp::Json& row,
                         std::chrono::milliseconds cache_ttl) {
    struct Snapshot {
        std::filesystem::path path;
        std::filesystem::file_time_type modified;
        std::size_t size;
        std::mutex mutex;
        bool loaded = false;
        std::string bytes;
    };
    auto snapshot = std::make_shared<Snapshot>();
    snapshot->path = std::filesystem::u8path(row.at("path").get<std::string>());
    snapshot->size = static_cast<std::size_t>(std::filesystem::file_size(snapshot->path));
    snapshot->modified = std::filesystem::last_write_time(snapshot->path);
    if (snapshot->size > 16 * 1024 * 1024)
        throw cymcp::Error("ConfigurationError", "A documentation resource exceeds 16 MiB");
    cymcp::Resource document;
    document.uri = row.at("uri").get<std::string>();
    document.name = row.at("name").get<std::string>();
    document.description = row.value("description", "CyShaderForge documentation");
    document.mime_type = row.value("mime_type", "text/markdown");
    document.binary = row.value("binary", false);
    document.size = snapshot->size;
    document.cache_ttl = cache_ttl;
    document.read = [snapshot](std::size_t offset, std::size_t length, const cymcp::CallContext& context) {
        CYMCP_INSIGHT_SCOPE("CyShaderForge/Documentation/Read");
        context.cancellation.check();
        std::lock_guard lock(snapshot->mutex);
        context.cancellation.check();
        if (!snapshot->loaded) {
            auto unchanged = [&] {
                return std::filesystem::file_size(snapshot->path) == snapshot->size &&
                       std::filesystem::last_write_time(snapshot->path) == snapshot->modified;
            };
            if (!unchanged())
                throw cymcp::Error("ResourceChanged", "Restart the application to read the updated documentation");
            std::ifstream input(snapshot->path, std::ios::binary);
            std::string bytes(snapshot->size, '\0');
            if (!input || !input.read(bytes.data(), static_cast<std::streamsize>(bytes.size())) || !unchanged())
                throw cymcp::Error("ResourceChanged", "Documentation could not be read as an immutable snapshot");
            context.cancellation.check();
            snapshot->bytes = std::move(bytes);
            snapshot->loaded = true;
        }
        return snapshot->bytes.substr(std::min(offset, snapshot->size), length);
    };
    resources.add(std::move(document));
}

inline cymcp::ToolGatewayOptions gateway_options(const cymcp::Json& config) {
    cymcp::ToolGatewayOptions options;
    options.inline_bytes = config.at("inline_bytes").get<std::size_t>();
    options.page_size = config.value("page_size", std::size_t{20});
    for (const auto& row : config.value("documentation", cymcp::Json::array())) {
        cymcp::DocumentationLink link;
        link.id = row.at("id").get<std::string>();
        link.title = row.at("title").get<std::string>();
        link.uri = row.at("uri").get<std::string>();
        link.kind = row.value("kind", "app");
        link.format = row.value("format", "link");
        link.mime_type = row.value("mime_type", "");
        link.description = row.value("description", "");
        link.language = row.value("language", "");
        link.version = row.value("version", "");
        options.documentation.push_back(std::move(link));
    }
    return options;
}
} // namespace cysf
