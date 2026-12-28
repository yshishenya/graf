// Isolated SDK test derivative: no change to the working checkout or production startup.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
const [repoArgument, outputArgument, expectedAppMain, scenario = 'problem', settingsOrigin, frozenManifest] = process.argv.slice(2);
assert(['problem', 'settings', 'startup-exit', 'shell-close', 'notification-context', 'settings-account-abc', 'storage-warning'].includes(scenario));
if (scenario === 'settings') assert(/^https:\/\/localhost:[1-9][0-9]{3,4}$/.test(settingsOrigin ?? '') &&
 Number(new URL(settingsOrigin).port) <= 65535, 'Settings requires a generated loopback HTTPS origin');
assert(repoArgument && outputArgument && /^[a-f0-9]{64}$/.test(expectedAppMain ?? ''),
 'Usage: node prepare-appmain-problem-ui.mjs <repo> <empty-test-directory> <expected-AppMain-SHA256>');
const repo = fs.realpathSync(repoArgument), output = fs.realpathSync(outputArgument);
assert(output !== repo && !output.startsWith(repo + path.sep) && fs.readdirSync(output).length === 0);
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const app = 'apps/windows/RecApp/AppMain.cpp', project = 'apps/windows/RecApp/GrafWindowsApp.vcxproj';
const prefix = 'apps/windows/Tests/GrafWindowsContractTests/';
let files, frozenInputs = null, frozenDigest = null;
if (scenario === 'settings-account-abc' || scenario === 'storage-warning') {
 assert(settingsOrigin === (scenario === 'storage-warning' ? 'native-only' : 'product') && frozenManifest,
  'Frozen scenario requires its mode and source manifest');
 const frozenBytes = fs.readFileSync(frozenManifest);
 const frozen = JSON.parse(frozenBytes.toString('utf8'));
 frozenInputs = frozen; frozenDigest = sha(frozenBytes);
 assert(frozen[app] === expectedAppMain, 'Frozen AppMain mismatch');
 files = Object.keys(frozen).sort();
 for (const name of files) {
  assert(name.startsWith('apps/windows/') && !name.split('/').includes('..') && /^[a-f0-9]{64}$/.test(frozen[name]));
  assert(fs.lstatSync(path.join(repo, name)).isFile());
  // Test-only changes are allowed, every product input remains pinned to Main's snapshot.
  if (scenario === 'storage-warning' || (!name.startsWith('apps/windows/Tests/') && !name.startsWith('apps/windows/scripts/')))
   assert.equal(sha(fs.readFileSync(path.join(repo, name))), frozen[name], `Frozen product drift: ${name}`);
 }
 if (scenario === 'settings-account-abc') {
  for (const name of ['AppMainSettingsAccountAbcFixture.h', 'AppMainSettingsAccountAbcLaunch.inc']) {
   assert(!files.includes(prefix + name)); files.push(prefix + name);
  }
 } else {
  for (const name of [app, project, prefix + 'AppMainProblemUiFixture.h', prefix + 'AppMainStorageWarningUiLaunch.inc'])
   assert(files.includes(name), `Missing frozen input: ${name}`);
 }
 files.sort();
} else {
 const git = spawnSync('git', ['-C', repo, 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', 'apps/windows'], {encoding:'utf8'});
 const removed = spawnSync('git', ['-C', repo, 'ls-files', '-z', '--deleted', '--', 'apps/windows'], {encoding:'utf8'});
 assert.equal(git.status, 0); assert.equal(removed.status, 0);
 const deleted = new Set(removed.stdout.split('\0').filter(Boolean));
 files = [...new Set(git.stdout.split('\0').filter(name => name && !deleted.has(name)))].sort();
}
const inputs = {}, outputs = {};
for (const name of files) {
 assert(name.startsWith('apps/windows/') && !name.split('/').includes('..'));
 assert(fs.lstatSync(path.join(repo, name)).isFile(), 'Only regular source inputs');
 const bytes = fs.readFileSync(path.join(repo, name)); inputs[name] = outputs[name] = sha(bytes);
 if (frozenInputs && (scenario === 'storage-warning' || (!name.startsWith('apps/windows/Tests/') && !name.startsWith('apps/windows/scripts/'))))
  assert.equal(inputs[name], frozenInputs[name], `Product changed while copying: ${name}`);
 fs.mkdirSync(path.dirname(path.join(output, name)), {recursive:true}); fs.writeFileSync(path.join(output, name), bytes, {flag:'wx'});
}
assert.equal(inputs[app], expectedAppMain);
const original = fs.readFileSync(path.join(output, app), 'utf8');
const section = (text, start, end) => {
 assert.equal(text.split(start).length, 2); assert.equal(text.split(end).length, 2);
 const first = text.indexOf(start), last = text.indexOf(end, first + start.length); assert(last > first);
 return text.slice(first, last);
};
const launchStart = '    void OnLaunched(LaunchActivatedEventArgs const&) {';
const launch = section(original, launchStart, '\nprivate:');
const fixture = scenario === 'settings-account-abc' ? 'AppMainSettingsAccountAbc' :
 scenario === 'settings' ? 'AppMainSettingsUi' :
 scenario === 'notification-context' ? 'AppMainNotificationContextUi' : 'AppMainProblemUi';
let derived;
if (scenario === 'startup-exit' || scenario === 'shell-close') {
 const once = (text, from, to) => { assert.equal(text.split(from).length, 2); return text.replace(from, to); };
 const preamble = section(launch, '        try {\n            const auto directory = localAppData();',
     '        Resources().MergedDictionaries().Append(XamlControlsResources());');
 let isolated = once(launch, preamble, ''); // No real attribution storage or protocol activation.
 const setup = fs.readFileSync(path.join(output, prefix + (scenario === 'startup-exit' ? 'AppMainStartupExitUiLaunch.inc' : 'AppMainShellCloseUiLaunch.inc')), 'utf8');
 isolated = once(isolated, '        window_.Content(root_);', '        window_.Content(root_);\n' + setup);
 isolated = once(isolated, 'capture_ = std::make_unique<NativeCapture>(localCustodyRoot(), selectAec());',
     `capture_ = std::make_unique<NativeCapture>(${scenario === 'startup-exit' ? 'startupExit' : 'shellClose'}->root, graf::windows::AecSelection{std::make_shared<graf::windows::testing::ProblemUiAec>(), false});`);
 isolated = once(isolated, '            capture_->startStorageValidation();',
     (scenario === 'startup-exit' ? '            startupExit->hold = graf::windows::NativeCaptureStorageTestPeer::holdStartup(*capture_);\n' : '') + '            throw std::runtime_error("generated startup failure");');
 isolated = once(isolated, 'window_.AppWindow().Title(L"GRAF");', `window_.AppWindow().Title(L"GRAF — isolated ${scenario} check");`);
 // The production close handlers and polling timer, including their placement,
 // are the subject under test; do not substitute a copied implementation.
 assert.equal(section(isolated, '        window_.AppWindow().Closing(', '        window_.Activated([this](auto const&, auto const&) {'),
     section(launch, '        window_.AppWindow().Closing(', '        window_.Activated([this](auto const&, auto const&) {'));
 derived = original.replace(launch, isolated);
} else {
 const body = fs.readFileSync(path.join(output, prefix +
     (scenario === 'storage-warning' ? 'AppMainStorageWarningUiLaunch.inc' : fixture + 'Launch.inc')), 'utf8');
 derived = original.replace(launch, launchStart + '\n' + body + '\n    }\n');
}
const initializer = 'graf::windows::AutomaticRecordingPolicy automaticPolicy_{verifiedTargets_};';
assert.equal(derived.split(initializer).length, 2);
derived = derived.replace(initializer, 'graf::windows::AutomaticRecordingPolicy automaticPolicy_{verifiedTargets_, graf::windows::AutomaticRecordingPreferenceStore{}};');
const entryStart = 'int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int) {';
const entry = section(derived, entryStart, '\n#else\n');
const testEntry = `${entryStart}
    try {
        winrt::init_apartment(winrt::apartment_type::single_threaded);
        winrt::Microsoft::UI::Xaml::Application::Start([](auto&&) { winrt::make<GrafApp>(); });
        return graf::windows::testing::problemUiResult;
    } catch (...) {
        std::fputs("AppMainProblemUiTests setup failed\\n", stderr); std::fflush(stderr); return 2;
    }
}
`;
derived = derived.replace(entry, testEntry);
if (scenario === 'storage-warning') {
 const derivativeLaunch = section(derived, launchStart, '\nprivate:');
 assert.equal(derived.replace(derivativeLaunch, launch).replace(testEntry, entry).replace(
  'graf::windows::AutomaticRecordingPolicy automaticPolicy_{verifiedTargets_, graf::windows::AutomaticRecordingPreferenceStore{}};', initializer),
  original, 'Storage UI changes only OnLaunched, automaticPolicy initializer and wWinMain');
}
// Main-approved R2 methodology delta: exactly one physical statement in the
// overlapping configureCabinet/recreate sections; product checkout stays intact.
const abcObserverStatement = '            graf::windows::testing::settingsAccountAbcBeforeAttach(webView_);\n';
if (scenario === 'settings-account-abc') {
 const point = '            meetingsSurface_.Children().InsertAt(index, webView_);\n' +
     '            cabinet_->webView().attach(webView_, environment);';
 assert.equal(derived.split(point).length, 2, 'Unique R2 pre-attach insertion point');
 assert(!derived.includes(abcObserverStatement));
 derived = derived.replace(point, point.replace('            cabinet_', abcObserverStatement + '            cabinet_'));
}
const methods = [
 ['configureCabinet', '    void configureCabinet()', '    void updateLocalRecordings()'],
 ['answerNativeSettings', '    std::string answerNativeSettings(', '    const graf::windows::VerifiedTargetIdentity* verifiedTarget('],
 ['bindNotificationContext', '    void bindNotificationContext()', '    void setLocalNotificationStatus('],
 ['interactionPermit', '    [[nodiscard]] graf::windows::InteractionPermit interactionPermit()', '    void invalidateNotificationInteraction()'],
 ['problemContextCurrent', '    [[nodiscard]] bool problemContextCurrent(', '    [[nodiscard]] bool problemActionCurrent('],
 ['problemActionCurrent', '    [[nodiscard]] bool problemActionCurrent(', '    void openProblemRecording('],
 ['openProblemRecording', '    void openProblemRecording(', '    void reconcileRecordingProblems()'],
 ['confirmLocalAction', '    void confirmLocalAction(', '    void showCabinetFallback('],
 ['pollLocalRecordingRemoval', '    void pollLocalRecordingRemoval()', '    // The shell retains only the charged reply address.'],
 ['reconcileRecordingProblems', '    void reconcileRecordingProblems()', '    void refreshSelectedRecording()'],
 ['refreshSelectedRecording', '    void refreshSelectedRecording()', '    bool calendarAuthCurrent(']
];
if (scenario === 'startup-exit' || scenario === 'shell-close') methods.push(
 ['exitPolicy', '    [[nodiscard]] bool shellExitJobsDrained()', '    bool recordingIndicatorAvailable()'],
 ['refreshNativeState', '    void refreshNativeState()', '    static void updateMeter('],
 ['showStartupError', '    void showStartupError(', '    static double reminderWallTime()']);
if (scenario === 'shell-close') methods.push(
 ['openMainWindow', '    void openMainWindow()', '    void openAccountSettings()'],
 ['refreshTrayAvailability', '    void refreshTrayAvailability()', '    void buildShell()'],
 ['recordingIndicator', '    bool recordingIndicatorAvailable()', '    void pauseResumeCapture()']);
if (scenario === 'storage-warning') methods.push(
 ['shellBuilders', '    void buildShell()', '    void handleCabinetNavigation('],
 ['refreshNativeState', '    void refreshNativeState()', '    static void updateMeter('],
 ['bannerDisclosure', '    void dismissProblemBanner()', '    void showStartupError('],
 ['publishCaptureState', '    void publishCaptureState()', '    void refreshNativeState()'],
 ['recordingIndicator', '    bool recordingIndicatorAvailable()', '    void pauseResumeCapture()'],
 ['refreshTrayAvailability', '    void refreshTrayAvailability()', '    void buildShell()'],
 ['canStartRecording', '    bool canStartRecording()', '    void recordCapture('],
 ['automaticPrerequisites', '    graf::windows::AutomaticRecordingPrerequisites automaticPrerequisites()', '    void refreshAutomaticRecording()']);
if (scenario === 'settings-account-abc') methods.push(
 ['receiveAuthSession', '    void receiveAuthSession(', '    void openMainWindow()'],
 ['recreateHandler', '        host.setRecreateHandler([this] {', '        // Choose the pending reader']);
const bindings = {}, instrumentedBindings = {};
for (const [name, start, end] of methods) {
 const before = section(original, start, end), after = section(derived, start, end);
 if (scenario === 'settings-account-abc' && ['configureCabinet', 'recreateHandler'].includes(name)) {
  assert.equal(after.split(abcObserverStatement).length, 2, 'Exactly one R2 observer statement per overlapping section');
  const restored = after.replace(abcObserverStatement, '');
  assert.equal(restored, before, 'R2 statement removal must restore exact original section');
  instrumentedBindings[name] = {original_sha256:sha(before), instrumented_sha256:sha(after),
      restored_sha256:sha(restored), removal_count:1};
 } else { assert.equal(after, before); bindings[name] = sha(before); }
}
const header = fs.readFileSync(path.join(output, prefix + fixture + 'Fixture.h'), 'utf8');
assert(!/^\s*#define\b/m.test(header), 'No production macro replacements');
const projectText = fs.readFileSync(path.join(output, project), 'utf8');
const item = '<ClCompile Include="AppMain.cpp" />'; assert.equal(projectText.split(item).length, 2);
const derivativeProject = projectText.replace(item, `<ClCompile Include="AppMain.cpp"><ForcedIncludeFiles>$(MSBuildProjectDirectory)\\..\\Tests\\GrafWindowsContractTests\\${fixture}Fixture.h;%(ForcedIncludeFiles)</ForcedIncludeFiles></ClCompile>`);
fs.writeFileSync(path.join(output, app), derived); fs.writeFileSync(path.join(output, project), derivativeProject);
outputs[app] = sha(derived); outputs[project] = sha(derivativeProject);
if (scenario === 'settings') {
 const cabinet = 'apps/windows/RecApp/Shell/CabinetWindow.h';
 const text = fs.readFileSync(path.join(output, cabinet), 'utf8');
 const constructor = 'CabinetWindow() = default;'; assert.equal(text.split(constructor).length, 2);
 const modified = text.replace(constructor, `CabinetWindow() : CabinetWindow(WebViewRoutePolicy("${settingsOrigin}")) {}`);
 fs.writeFileSync(path.join(output, cabinet), modified); outputs[cabinet] = sha(modified);
}
for (const [name, data] of Object.entries({'source.json':inputs, 'test-source.json':outputs,
 'appmain-test-bindings.json':{scenario, settings_origin:settingsOrigin, production:expectedAppMain, derivative:outputs[app], replacements:[['startup-exit','shell-close'].includes(scenario) ? 'OnLaunched isolated preamble/observer/capture/startup fault/title; original close handlers and timer retained' : 'OnLaunched','automaticPolicy_','wWinMain', ...(scenario === 'settings' ? ['CabinetWindow default constructor (test origin only)'] : []), ...(scenario === 'settings-account-abc' ? ['one pre-attach observer statement in overlapping configureCabinet/recreateHandler sections'] : [])],
     forced_include_compile_item:'AppMain.cpp', unchanged_methods:bindings,
     ...(scenario === 'settings-account-abc' ? {instrumented_sections:instrumentedBindings,
         observer_statement:abcObserverStatement, observer_statement_count:derived.split(abcObserverStatement).length - 1,
         fixture_wiring:'OnLaunched installs one test-only synchronous callback, observes initial control, clears callback at terminal; missing/throwing callback aborts attach',
         methodology:'11 exact + 2 overlapping instrumented sections; no 13/13 exact claim'} : {}),
     ...(scenario === 'storage-warning' ? {storage_warning_methodology:{
         genuine_empty_storage_worker:true, synthetic_inputs:'last-query scalars and session/privacy UI states only',
         fabricated_owner_ready_writer:false, active_writer_branch_tested:false, no_capture_account_tls:true,
         unloaded_webview_removed:true, scratch_cleanup:'retained; no delete API',
         dispatcher_deadline_ms:180000, terminal_drain_ms:10000, requires_main_job_bound_ms:300000,
         product_methods_instrumented:0, outside_three_replacements_byte_identical:true}} : {}),
     frozen_manifest_sha256:frozenDigest,
     sequential_only:scenario === 'settings-account-abc' || scenario === 'storage-warning', installed_acceptance:false}}))
 fs.writeFileSync(path.join(output, name), JSON.stringify(data, null, 2)+'\n', {flag:'wx'});
console.log(JSON.stringify({inputs:files.length, original:expectedAppMain, derivative:outputs[app], method_count:methods.length}));
