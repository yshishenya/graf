#pragma once

#include <filesystem>
#include <string>

namespace graf::windows {

enum class WorkspaceZoomCommand {
    increase,
    decrease,
    reset,
};

struct WorkspaceZoomPreference {
    static constexpr double defaultValue = 1.0;
    static constexpr double minimumValue = 0.8;
    static constexpr double maximumValue = 2.0;
    static constexpr double step = 0.1;

    double value = defaultValue;

    constexpr WorkspaceZoomPreference() noexcept = default;
    WorkspaceZoomPreference(double rawValue) noexcept : value(normalized(rawValue)) {}

    [[nodiscard]] static double normalized(double rawValue) noexcept;
    [[nodiscard]] WorkspaceZoomPreference applying(WorkspaceZoomCommand command) const noexcept;
    [[nodiscard]] int percentage() const noexcept;
    [[nodiscard]] std::string cssZoomValue() const;

    [[nodiscard]] bool operator==(const WorkspaceZoomPreference& other) const noexcept {
        return value == other.value;
    }
    [[nodiscard]] bool operator!=(const WorkspaceZoomPreference& other) const noexcept {
        return !(*this == other);
    }
};

class WorkspaceZoomStore final {
public:
    explicit WorkspaceZoomStore(std::filesystem::path storagePath = defaultStoragePath());

    [[nodiscard]] static std::filesystem::path defaultStoragePath();
    [[nodiscard]] WorkspaceZoomPreference preference() const noexcept { return preference_; }

    void apply(WorkspaceZoomCommand command);
    void set(WorkspaceZoomPreference preference);

private:
    std::filesystem::path storagePath_;
    WorkspaceZoomPreference preference_;

    [[nodiscard]] static WorkspaceZoomPreference load(const std::filesystem::path& path);
    void persist() const;
};

} // namespace graf::windows
