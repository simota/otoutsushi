"""Writes ios/Otoutsushi.xcodeproj from the files under ios/App.

The project is generated rather than edited by hand so that adding a source file is one
command, and object IDs stay stable (derived from each object's role and path).
Run from anywhere after adding or removing files:

    python3 ios/scripts/generate_xcodeproj.py

Targets: the Otoutsushi app (iOS 17+, iPhone and iPad) linking the local Swift package
OtoutsushiKit, and OtoutsushiUITests. The package's own unit tests run with `swift test`
in ios/OtoutsushiKit or with its scheme in Xcode.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

IOS = Path(__file__).resolve().parents[1]
APP = IOS / "App/Otoutsushi"
UITESTS = IOS / "App/OtoutsushiUITests"
OUT = IOS / "Otoutsushi.xcodeproj"
BUNDLE_ID = "com.otoutsushi.studio"
DEPLOYMENT = "17.0"


def oid(*parts: str) -> str:
    return hashlib.md5("/".join(parts).encode()).hexdigest()[:24].upper()


def q(value: str) -> str:
    """A value as the project format writes it: bare when safe, else quoted."""
    if value and all(c.isalnum() or c in "._/" for c in value) and not value.startswith("/"):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


objects: dict[str, dict[str, list[str]]] = {}


def add(isa: str, ident: str, body: list[str]) -> str:
    objects.setdefault(isa, {})[ident] = body
    return ident


def file_type(path: Path) -> str:
    return {
        ".swift": "sourcecode.swift",
        ".plist": "text.plist.xml",
        ".xcassets": "folder.assetcatalog",
        ".xcprivacy": "text.xml",
    }[path.suffix]


def group(path: Path, root: Path, name_in_parent: str, sources: list, resources: list) -> str:
    """A group for a folder, with its files and subfolders, collecting build files."""
    children = []
    entries = sorted(path.iterdir(), key=lambda p: (p.suffix != "" and p.suffix != ".xcassets", p.name))
    for entry in entries:
        rel = str(entry.relative_to(root))
        if entry.is_dir() and entry.suffix != ".xcassets":
            children.append(group(entry, root, entry.name, sources, resources))
            continue
        if entry.name.startswith("."):
            continue
        ref = add(
            "PBXFileReference",
            oid("file", rel),
            [f"lastKnownFileType = {file_type(entry)};", f"path = {q(entry.name)};", 'sourceTree = "<group>";'],
        )
        children.append(ref)
        if entry.suffix == ".swift":
            sources.append((ref, entry.name, rel))
        elif entry.suffix in (".xcassets", ".xcprivacy"):
            resources.append((ref, entry.name, rel))
    return add(
        "PBXGroup",
        oid("group", str(path.relative_to(IOS))),
        ["children = (", *[f"\t{c}," for c in children], ");", f"path = {q(name_in_parent)};", 'sourceTree = "<group>";'],
    )


def build_files(target: str, items: list) -> list[str]:
    ids = []
    for ref, name, rel in items:
        ids.append(add("PBXBuildFile", oid("build", target, rel), [f"fileRef = {ref};"]))
    return ids


def phase(isa: str, target: str, files: list[str]) -> str:
    return add(
        isa,
        oid(isa, target),
        ["buildActionMask = 2147483647;", "files = (", *[f"\t{f}," for f in files], ");", "runOnlyForDeploymentPostprocessing = 0;"],
    )


def config_list(owner: str, configs: dict[str, dict[str, str]]) -> str:
    ids = []
    for name, settings in configs.items():
        lines = ["buildSettings = {"]
        for key in sorted(settings):
            value = settings[key]
            if isinstance(value, list):
                lines.append(f"\t{key} = (")
                lines += [f"\t\t{q(v)}," for v in value]
                lines.append("\t);")
            else:
                lines.append(f"\t{key} = {q(value)};")
        lines += ["};", f"name = {name};"]
        ids.append(add("XCBuildConfiguration", oid("config", owner, name), lines))
    return add(
        "XCConfigurationList",
        oid("configlist", owner),
        ["buildConfigurations = (", *[f"\t{i}," for i in ids], ");", "defaultConfigurationIsVisible = 0;", "defaultConfigurationName = Release;"],
    )


def main() -> None:
    app_sources: list = []
    app_resources: list = []
    app_group = group(APP, APP.parent, "Otoutsushi", app_sources, app_resources)
    test_sources: list = []
    test_group = group(UITESTS, UITESTS.parent, "OtoutsushiUITests", test_sources, [])
    # The App folder holds both groups; their paths are relative to it.
    app_folder = add(
        "PBXGroup",
        oid("group", "App"),
        ["children = (", f"\t{app_group},", f"\t{test_group},", ");", "path = App;", 'sourceTree = "<group>";'],
    )
    package_ref = add(
        "PBXFileReference",
        oid("file", "OtoutsushiKit"),
        ["lastKnownFileType = wrapper;", "path = OtoutsushiKit;", 'sourceTree = "<group>";'],
    )
    app_product = add(
        "PBXFileReference",
        oid("product", "Otoutsushi"),
        ["explicitFileType = wrapper.application;", "includeInIndex = 0;", "path = Otoutsushi.app;", "sourceTree = BUILT_PRODUCTS_DIR;"],
    )
    test_product = add(
        "PBXFileReference",
        oid("product", "OtoutsushiUITests"),
        ["explicitFileType = wrapper.cfbundle;", "includeInIndex = 0;", "path = OtoutsushiUITests.xctest;", "sourceTree = BUILT_PRODUCTS_DIR;"],
    )
    products = add(
        "PBXGroup", oid("group", "Products"), ["children = (", f"\t{app_product},", f"\t{test_product},", ");", "name = Products;", 'sourceTree = "<group>";']
    )
    frameworks = add("PBXGroup", oid("group", "Frameworks"), ["children = (", ");", "name = Frameworks;", 'sourceTree = "<group>";'])
    main_group = add(
        "PBXGroup",
        oid("group", "main"),
        ["children = (", f"\t{package_ref},", f"\t{app_folder},", f"\t{frameworks},", f"\t{products},", ");", 'sourceTree = "<group>";'],
    )

    package = add("XCLocalSwiftPackageReference", oid("package", "OtoutsushiKit"), ["relativePath = OtoutsushiKit;"])
    product_dep = add("XCSwiftPackageProductDependency", oid("packageproduct", "OtoutsushiKit"), ["productName = OtoutsushiKit;"])
    kit_build = add("PBXBuildFile", oid("build", "Otoutsushi", "OtoutsushiKit"), [f"productRef = {product_dep};"])

    app_phases = [
        phase("PBXSourcesBuildPhase", "Otoutsushi", build_files("Otoutsushi", app_sources)),
        phase("PBXFrameworksBuildPhase", "Otoutsushi", [kit_build]),
        phase("PBXResourcesBuildPhase", "Otoutsushi", build_files("Otoutsushi", app_resources)),
    ]
    test_phases = [
        phase("PBXSourcesBuildPhase", "OtoutsushiUITests", build_files("OtoutsushiUITests", test_sources)),
        phase("PBXFrameworksBuildPhase", "OtoutsushiUITests", []),
        phase("PBXResourcesBuildPhase", "OtoutsushiUITests", []),
    ]

    common = {
        "ALWAYS_SEARCH_USER_PATHS": "NO",
        "ASSETCATALOG_COMPILER_GENERATE_SWIFT_ASSET_SYMBOL_EXTENSIONS": "YES",
        "CLANG_ANALYZER_NONNULL": "YES",
        "CLANG_ENABLE_MODULES": "YES",
        "CLANG_ENABLE_OBJC_ARC": "YES",
        "CLANG_WARN_DOCUMENTATION_COMMENTS": "YES",
        "CLANG_WARN_UNGUARDED_AVAILABILITY": "YES_AGGRESSIVE",
        "COPY_PHASE_STRIP": "NO",
        "ENABLE_STRICT_OBJC_MSGSEND": "YES",
        "ENABLE_USER_SCRIPT_SANDBOXING": "YES",
        "GCC_C_LANGUAGE_STANDARD": "gnu17",
        "GCC_NO_COMMON_BLOCKS": "YES",
        "GCC_WARN_UNINITIALIZED_AUTOS": "YES_AGGRESSIVE",
        "GCC_WARN_UNUSED_VARIABLE": "YES",
        "IPHONEOS_DEPLOYMENT_TARGET": DEPLOYMENT,
        "LOCALIZATION_PREFERS_STRING_CATALOGS": "YES",
        "SDKROOT": "iphoneos",
        "SWIFT_VERSION": "5.0",
    }
    project_configs = config_list(
        "project",
        {
            "Debug": common
            | {
                "DEBUG_INFORMATION_FORMAT": "dwarf",
                "ENABLE_TESTABILITY": "YES",
                "GCC_OPTIMIZATION_LEVEL": "0",
                "GCC_PREPROCESSOR_DEFINITIONS": ["DEBUG=1", "$(inherited)"],
                "MTL_ENABLE_DEBUG_INFO": "INCLUDE_SOURCE",
                "ONLY_ACTIVE_ARCH": "YES",
                "SWIFT_ACTIVE_COMPILATION_CONDITIONS": "DEBUG $(inherited)",
                "SWIFT_OPTIMIZATION_LEVEL": "-Onone",
            },
            "Release": common
            | {
                "DEBUG_INFORMATION_FORMAT": "dwarf-with-dsym",
                "ENABLE_NS_ASSERTIONS": "NO",
                "MTL_ENABLE_DEBUG_INFO": "NO",
                "SWIFT_COMPILATION_MODE": "wholemodule",
                "VALIDATE_PRODUCT": "YES",
            },
        },
    )
    app_settings = {
        "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon",
        "ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME": "AccentColor",
        "CODE_SIGN_STYLE": "Automatic",
        "CURRENT_PROJECT_VERSION": "1",
        "DEVELOPMENT_TEAM": "",
        "ENABLE_PREVIEWS": "YES",
        "GENERATE_INFOPLIST_FILE": "NO",
        "INFOPLIST_FILE": "App/Otoutsushi/Resources/Info.plist",
        "LD_RUNPATH_SEARCH_PATHS": ["$(inherited)", "@executable_path/Frameworks"],
        "MARKETING_VERSION": "0.1.0",
        "PRODUCT_BUNDLE_IDENTIFIER": BUNDLE_ID,
        "PRODUCT_NAME": "$(TARGET_NAME)",
        "SWIFT_EMIT_LOC_STRINGS": "YES",
        "TARGETED_DEVICE_FAMILY": "1,2",
    }
    app_configs = config_list("Otoutsushi", {"Debug": app_settings, "Release": app_settings})
    test_settings = {
        "CODE_SIGN_STYLE": "Automatic",
        "CURRENT_PROJECT_VERSION": "1",
        "DEVELOPMENT_TEAM": "",
        "GENERATE_INFOPLIST_FILE": "YES",
        "MARKETING_VERSION": "0.1.0",
        "PRODUCT_BUNDLE_IDENTIFIER": BUNDLE_ID + ".uitests",
        "PRODUCT_NAME": "$(TARGET_NAME)",
        "SWIFT_EMIT_LOC_STRINGS": "NO",
        "TARGETED_DEVICE_FAMILY": "1,2",
        "TEST_TARGET_NAME": "Otoutsushi",
    }
    test_configs = config_list("OtoutsushiUITests", {"Debug": test_settings, "Release": test_settings})

    project_id = oid("project")
    app_target = oid("target", "Otoutsushi")
    test_target = oid("target", "OtoutsushiUITests")
    proxy = add(
        "PBXContainerItemProxy",
        oid("proxy", "Otoutsushi"),
        [f"containerPortal = {project_id};", "proxyType = 1;", f"remoteGlobalIDString = {app_target};", "remoteInfo = Otoutsushi;"],
    )
    dependency = add("PBXTargetDependency", oid("dependency", "Otoutsushi"), [f"target = {app_target};", f"targetProxy = {proxy};"])
    add(
        "PBXNativeTarget",
        app_target,
        [
            f"buildConfigurationList = {app_configs};",
            "buildPhases = (", *[f"\t{p}," for p in app_phases], ");",
            "buildRules = (", ");",
            "dependencies = (", ");",
            "name = Otoutsushi;",
            "packageProductDependencies = (", f"\t{product_dep},", ");",
            "productName = Otoutsushi;",
            f"productReference = {app_product};",
            'productType = "com.apple.product-type.application";',
        ],
    )
    add(
        "PBXNativeTarget",
        test_target,
        [
            f"buildConfigurationList = {test_configs};",
            "buildPhases = (", *[f"\t{p}," for p in test_phases], ");",
            "buildRules = (", ");",
            "dependencies = (", f"\t{dependency},", ");",
            "name = OtoutsushiUITests;",
            "productName = OtoutsushiUITests;",
            f"productReference = {test_product};",
            'productType = "com.apple.product-type.bundle.ui-testing";',
        ],
    )
    add(
        "PBXProject",
        project_id,
        [
            "attributes = {",
            "\tBuildIndependentTargetsInParallel = 1;",
            "\tLastSwiftUpdateCheck = 1600;",
            "\tLastUpgradeCheck = 1600;",
            "\tTargetAttributes = {",
            f"\t\t{app_target} = {{ CreatedOnToolsVersion = 16.0; }};",
            f"\t\t{test_target} = {{ CreatedOnToolsVersion = 16.0; TestTargetID = {app_target}; }};",
            "\t};",
            "};",
            f"buildConfigurationList = {project_configs};",
            "compatibilityVersion = \"Xcode 15.0\";",
            "developmentRegion = ja;",
            "hasScannedForEncodings = 0;",
            "knownRegions = (", "\tja,", "\ten,", "\tBase,", ");",
            f"mainGroup = {main_group};",
            "packageReferences = (", f"\t{package},", ");",
            f"productRefGroup = {products};",
            'projectDirPath = "";',
            'projectRoot = "";',
            "targets = (", f"\t{app_target},", f"\t{test_target},", ");",
        ],
    )

    lines = ["// !$*UTF8*$!", "{", "\tarchiveVersion = 1;", "\tclasses = {", "\t};", "\tobjectVersion = 60;", "\tobjects = {"]
    for isa in sorted(objects):
        lines += ["", f"/* Begin {isa} section */"]
        for ident in sorted(objects[isa]):
            body = objects[isa][ident]
            lines.append(f"\t\t{ident} = {{")
            lines.append(f"\t\t\tisa = {isa};")
            lines += [f"\t\t\t{line}" for line in body]
            lines.append("\t\t};")
        lines.append(f"/* End {isa} section */")
    lines += ["\t};", f"\trootObject = {project_id};", "}", ""]
    OUT.mkdir(exist_ok=True)
    (OUT / "project.pbxproj").write_text("\n".join(lines), encoding="utf-8")

    workspace = OUT / "project.xcworkspace"
    workspace.mkdir(exist_ok=True)
    (workspace / "contents.xcworkspacedata").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<Workspace\n   version = "1.0">\n'
        '   <FileRef\n      location = "self:">\n   </FileRef>\n</Workspace>\n',
        encoding="utf-8",
    )
    schemes = OUT / "xcshareddata/xcschemes"
    schemes.mkdir(parents=True, exist_ok=True)
    (schemes / "Otoutsushi.xcscheme").write_text(scheme(app_target, test_target), encoding="utf-8")
    count = sum(len(v) for v in objects.values())
    print(f"Wrote {OUT.relative_to(IOS.parent)} ({len(app_sources)} app sources, {len(test_sources)} UI test sources, {count} objects)")


def scheme(app: str, tests: str) -> str:
    ref = lambda ident, name, product: (  # noqa: E731
        f'            <BuildableReference\n               BuildableIdentifier = "primary"\n'
        f'               BlueprintIdentifier = "{ident}"\n               BuildableName = "{product}"\n'
        f'               BlueprintName = "{name}"\n               ReferencedContainer = "container:Otoutsushi.xcodeproj">\n'
        f"            </BuildableReference>\n"
    )
    app_ref = ref(app, "Otoutsushi", "Otoutsushi.app")
    test_ref = ref(tests, "OtoutsushiUITests", "OtoutsushiUITests.xctest")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Scheme
   LastUpgradeVersion = "1600"
   version = "1.7">
   <BuildAction
      parallelizeBuildables = "YES"
      buildImplicitDependencies = "YES">
      <BuildActionEntries>
         <BuildActionEntry
            buildForTesting = "YES"
            buildForRunning = "YES"
            buildForProfiling = "YES"
            buildForArchiving = "YES"
            buildForAnalyzing = "YES">
{app_ref}         </BuildActionEntry>
      </BuildActionEntries>
   </BuildAction>
   <TestAction
      buildConfiguration = "Debug"
      selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB"
      selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB"
      shouldUseLaunchSchemeArgsEnv = "YES">
      <Testables>
         <TestableReference
            skipped = "NO">
{test_ref}         </TestableReference>
      </Testables>
   </TestAction>
   <LaunchAction
      buildConfiguration = "Debug"
      selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB"
      selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB"
      launchStyle = "0"
      useCustomWorkingDirectory = "NO"
      ignoresPersistentStateOnLaunch = "NO"
      debugDocumentVersioning = "YES"
      debugServiceExtension = "internal"
      allowLocationSimulation = "YES">
      <BuildableProductRunnable
         runnableDebuggingMode = "0">
{app_ref.replace("            ", "         ", 1)}      </BuildableProductRunnable>
   </LaunchAction>
   <ProfileAction
      buildConfiguration = "Release"
      shouldUseLaunchSchemeArgsEnv = "YES"
      savedToolIdentifier = ""
      useCustomWorkingDirectory = "NO"
      debugDocumentVersioning = "YES">
   </ProfileAction>
   <AnalyzeAction
      buildConfiguration = "Debug">
   </AnalyzeAction>
   <ArchiveAction
      buildConfiguration = "Release"
      revealArchiveInOrganizer = "YES">
   </ArchiveAction>
</Scheme>
"""


if __name__ == "__main__":
    main()
