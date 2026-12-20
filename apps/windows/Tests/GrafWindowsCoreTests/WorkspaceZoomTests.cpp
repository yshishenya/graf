#include "Web/WorkspaceZoom.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <limits>
#include <string>

using namespace graf::windows;

namespace {

std::filesystem::path uniqueTempFile(const std::string& label) {
    const auto stamp = std::to_string(
        std::chrono::steady_clock::now().time_since_epoch().count());
    return std::filesystem::temp_directory_path() /
        ("graf-workspace-zoom-" + label + "-" + stamp + ".txt");
}

void expectClose(double actual, double expected) {
    assert(std::fabs(actual - expected) < 0.0001);
}

} // namespace

int main() {
    expectClose(WorkspaceZoomPreference::defaultValue, 1.0);
    expectClose(WorkspaceZoomPreference::minimumValue, 0.8);
    expectClose(WorkspaceZoomPreference::maximumValue, 2.0);
    expectClose(WorkspaceZoomPreference::step, 0.1);
    expectClose(WorkspaceZoomPreference().value, 1.0);
    assert(WorkspaceZoomPreference().percentage() == 100);
    assert(WorkspaceZoomPreference().cssZoomValue().empty());

    WorkspaceZoomPreference pref;
    for (int i = 0; i < 4; ++i) pref = pref.applying(WorkspaceZoomCommand::decrease);
    expectClose(pref.value, 0.8);
    assert(pref.percentage() == 80);
    assert(pref.cssZoomValue() == "0.8");

    for (int i = 0; i < 20; ++i) pref = pref.applying(WorkspaceZoomCommand::increase);
    expectClose(pref.value, 2.0);
    assert(pref.percentage() == 200);
    assert(pref.cssZoomValue() == "2.0");

    pref = pref.applying(WorkspaceZoomCommand::reset);
    expectClose(pref.value, 1.0);
    assert(pref.percentage() == 100);

    // Non-finite inputs recover to default.
    expectClose(WorkspaceZoomPreference(std::numeric_limits<double>::quiet_NaN()).value, 1.0);
    expectClose(WorkspaceZoomPreference(std::numeric_limits<double>::infinity()).value, 1.0);

    // Persistence round-trip and out-of-range reset parity with macOS WorkspaceZoomTests.
    const auto path = uniqueTempFile("roundtrip");
    std::error_code ec;
    std::filesystem::remove(path, ec);
    {
        WorkspaceZoomStore store(path);
        expectClose(store.preference().value, 1.0);
        store.apply(WorkspaceZoomCommand::increase);
        store.apply(WorkspaceZoomCommand::increase);
        expectClose(store.preference().value, 1.2);
    }
    {
        WorkspaceZoomStore restored(path);
        expectClose(restored.preference().value, 1.2);
    }
    {
        std::ofstream bad(path, std::ios::binary | std::ios::trunc);
        bad << "2.1\n";
    }
    {
        WorkspaceZoomStore rejected(path);
        expectClose(rejected.preference().value, 1.0);
    }
    {
        std::ofstream validMax(path, std::ios::binary | std::ios::trunc);
        validMax << "2.0\n";
    }
    {
        WorkspaceZoomStore acceptedMax(path);
        expectClose(acceptedMax.preference().value, 2.0);
    }
    std::filesystem::remove(path, ec);
    return 0;
}
