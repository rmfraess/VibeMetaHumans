# VibeMetaHumans build common-folder tests. Run only in a disposable host project with this plugin enabled, by a
# runner that owns the editor's shutdown (this file never quits the editor). Set VMH_TEST_DISPOSABLE_HOST=1,
# VMH_TEST_HOST_UPROJECT=<that .uproject> and VMH_TEST_OUT=<new absolute folder> in the editor's environment, run the
# file in its own globals, then wait (letting the editor tick) until its DONE global is True; the async part finishes
# on later editor ticks. E.g. a VibeUE run_isolated_editor.py bridge script: exec this file in a fresh dict, then
# `while not g.get("DONE"): await asyncio.sleep(1)`.
# Builds a blank-template character (with the engine's archetype face rig, so no sign-in) with and without a
# common folder and checks where each build's meshes find their skeletons, that refused folders build nothing, that a
# conflicting common folder reports BUILD_FAILED, and that /Game/MetaHumans/Common does not change.
# Writes <VMH_TEST_OUT>/build_common_folder.json (one entry per check: ok + details), then sets DONE.
# Everything goes under a new /Game/VmhTest/CommonFolder_<random> folder (create_character saves the character asset),
# which the test deletes when it ends unless a build's outcome is uncertain (then it is kept, and the run fails).
import json
import os
import time
import traceback
import uuid

import unreal

mh, obj, EAL = unreal.MetaHumanCharacterService, unreal.MetaHumanObjectService, unreal.EditorAssetLibrary
sub = unreal.get_editor_subsystem(unreal.MetaHumanCharacterEditorSubsystem)  # native 5.9 edit/import/can-build
# Disposable hosts only: the test creates, builds and deletes content. It refuses (RuntimeError, editor left as is)
# unless this process opted in, names this exact host project as its dedicated host, and gives a fresh output folder.
if os.environ.get("VMH_TEST_DISPOSABLE_HOST") != "1":
    raise RuntimeError("build_common_folder: refused; set VMH_TEST_DISPOSABLE_HOST=1 for this process")
_host = os.path.normcase(os.path.abspath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.get_project_file_path())))
if os.path.normcase(os.path.abspath(os.environ.get("VMH_TEST_HOST_UPROJECT", ""))) != _host:
    raise RuntimeError(f"build_common_folder: refused; VMH_TEST_HOST_UPROJECT must name this dedicated host ({_host})")
TEST = f"/Game/VmhTest/CommonFolder_{uuid.uuid4().hex}"
NAME = "MH_CommonFolder"
DEFAULT_COMMON = "/Game/MetaHumans/Common"
PLUGIN_ROOT = "/MetaHumanCharacter/"
DNA = os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.engine_plugins_dir()),
                   "MetaHuman/MetaHumanCoreTechLib/Content/ArchetypeDNA/SKM_Face.dna")
OUT = os.environ.get("VMH_TEST_OUT", "")
if not OUT or not os.path.isabs(OUT) or os.path.exists(OUT):
    raise RuntimeError(f"build_common_folder: refused; VMH_TEST_OUT must be an absolute folder that does not exist yet ({OUT!r})")
os.makedirs(OUT)  # fresh, this run's own; the results JSON is created exclusively in it
results = {}
character = ""
owned = False  # set once this run has created TEST; only then is it deleted
retain = False  # True while a submitted build_async may be in flight or its outcome is unknown: keep everything as is
DONE = False  # set by finish(), after the results JSON is written; a runner waits for it
ASYNC_DEADLINE_S = float(os.environ.get("VMH_TEST_ASYNC_DEADLINE_S", "1800"))


class Uncertain(Exception):
    """A build_async submission or status whose outcome is not known: stop, build nothing more, keep the fixture."""


def submit_async(*args, **kwargs):
    """build_async, with retain set BEFORE submitting; cleared only on a definitive rejection (success False with an
    error_code and no exception). A queued build keeps retain until get_build_status reports done or failed."""
    global retain
    retain = True
    r = call(mh.build_async, *args, **kwargs)
    if r.get("success") is False and r.get("error_code") and "exception" not in r:
        retain = False
    return r


def check(name, ok, details=None):
    results[name] = {"ok": bool(ok), "details": details}


def assets(folder):
    return sorted(EAL.list_assets(folder, recursive=True, include_folder=False)) if EAL.does_directory_exist(folder) else []


def mesh_skeletons(output_folder):
    """{mesh name: skeleton package or None} for the skeletal meshes in the character's own output folder."""
    found = {}
    for path in assets(output_folder):
        asset = EAL.load_asset(path)
        if isinstance(asset, unreal.SkeletalMesh):
            skeleton = asset.skeleton
            found[path.split(".")[0].rsplit("/", 1)[-1]] = skeleton.get_path_name().split(".")[0] if skeleton else None
    return found


def skeletons_under(skeletons, prefix):
    """The body and face meshes exist and every mesh's skeleton is under prefix."""
    names = list(skeletons)
    return (any(n.endswith("_BodyMesh") for n in names) and any(n.endswith("_FaceMesh") for n in names) and
            all(v is not None and v.startswith(prefix) for v in skeletons.values()))


def absent(folder):
    """True if UE knows no folder and no assets at folder (EditorAssetLibrary and the asset registry agree)."""
    registry = unreal.AssetRegistryHelpers.get_asset_registry()
    return not EAL.does_directory_exist(folder) and not registry.get_assets_by_path(folder, recursive=True)


def close_for_edit(char_obj):
    """remove_object_to_edit, only for a character the subsystem has open for editing."""
    if char_obj is not None and sub.is_object_added_for_editing(char_obj):
        sub.remove_object_to_edit(char_obj)


def invoke(fn, *args):
    """submit_async for build_async (it tracks retain), call() for everything else."""
    return fn(*args) if fn is submit_async else call(fn, *args)


def call(fn, *args, **kwargs):
    """The parsed result, or {"exception": ...}: an exception would discard a build's result, and a plugin without
    the common_folder_path argument raises TypeError (a failed check, not a crashed test)."""
    try:
        return json.loads(fn(*args, **kwargs))
    except (RuntimeError, TypeError) as e:
        return {"exception": f"{type(e).__name__}: {str(e)[:400]}"}


def status():
    return call(mh.get_build_status, character).get("status")


def messages(result):
    """The build's script messages if they are a non-empty list of strings, else None."""
    m = result.get("script_messages")
    return m if isinstance(m, list) and m and all(isinstance(x, str) for x in m) else None


def plant_conflict(common):
    """An asset of the wrong class where the build copies the face skeleton: the engine's copy-conflict case."""
    return unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "Face_Archetype_Skeleton", common + "/Face", unreal.MaterialFunction, unreal.MaterialFunctionFactoryNew())


def names_conflict(result):
    text = json.dumps(result.get("build_errors"))
    return "Face_Archetype_Skeleton" in text and "MaterialFunction" in text


def built(result, build_path, common):
    """A successful build of this character into build_path that names the common folder it used."""
    return (result.get("success") is True and result.get("common_folder") == common and
            result.get("blueprints") == [f"{build_path}/{NAME}/BP_{NAME}.BP_{NAME}"])


def finish():
    global DONE
    try:
        if character and not retain:  # an uncertain build may still hold the character: leave it open
            close_for_edit(EAL.load_asset(character))
    except Exception:
        check("cleanup closes the character for editing", False, traceback.format_exc()[-600:])
    try:
        check(f"{DEFAULT_COMMON} absent at the end", absent(DEFAULT_COMMON), assets(DEFAULT_COMMON)[:20])
    except Exception:
        check(f"{DEFAULT_COMMON} absent at the end", False, traceback.format_exc()[-600:])
    if retain:
        check("fixture retained for inspection", False, f"{TEST} kept: a build's outcome is unknown")
    elif owned and TEST.startswith("/Game/VmhTest/CommonFolder_"):
        try:
            if EAL.does_directory_exist(TEST) and not EAL.delete_directory(TEST):
                check("cleanup deletes the test folder", False, f"could not delete {TEST}")
            check("cleanup leaves the test folder absent", absent(TEST), assets(TEST)[:20])
        except Exception:
            check("cleanup leaves the test folder absent", False, traceback.format_exc()[-600:])
    path = os.path.join(OUT, "build_common_folder.json")
    with open(path, "x", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    failed = [k for k, v in results.items() if not v["ok"]]
    unreal.log(f"build_common_folder: {len(results) - len(failed)} ok, {len(failed)} failed {failed} -> {path}")
    DONE = True


try:
    if EAL.does_directory_exist(TEST):
        raise RuntimeError(f"{TEST} already exists; not touching it")
    if not absent(DEFAULT_COMMON):
        raise RuntimeError(f"{DEFAULT_COMMON} exists in this host: not a disposable host, not touching it")
    owned = True
    character = json.loads(mh.create_character(TEST, NAME, ""))["character"]
    subsystem = sub
    close_for_edit(EAL.load_asset(character))  # refusals are checked on a character that is not open for editing

    # Refused folders: nothing is built, queued or opened for editing.
    refused = {
        "not a content path": "NoMount/Common",
        "unmounted root": "/NoSuchMount/Common",
        "engine content": "/Engine/VmhCommon",
        "engine plugin content": PLUGIN_ROOT + "VmhCommon",
        "the output folder": f"{TEST}/Bad/{NAME}",
        "inside the output folder": f"{TEST}/Bad/{NAME}/Common",
        "a folder containing the output folder": f"{TEST}/Bad",
        "a folder over 160 characters": TEST + "/" + "x" * 160,
    }
    for fn_name, fn in (("build", mh.build), ("build_async", submit_async)):
        for why, folder in refused.items():
            r = invoke(fn, character, "Cinematic", "Cinematic", TEST + "/Bad", "", False, folder)
            check(f"{fn_name} refuses {why}", r.get("success") is False and r.get("error_code") == "BAD_COMMON_FOLDER", r)
            if retain:
                raise Uncertain(f"build_async ({why}) was not definitively refused: {r}")
        for why, build_path in (("without a build path", ""), ("with a build path outside /Game", "/NoSuchMount/Out"),
                                ("with /Game itself as the build path", "/Game")):
            r = invoke(fn, character, "Cinematic", "Cinematic", build_path, "", False, TEST + "/BadCommon")
            check(f"{fn_name} refuses a common folder {why}", r.get("success") is False and
                  r.get("error_code") == "BAD_COMMON_FOLDER", r)
            if retain:
                raise Uncertain(f"build_async ({why}) was not definitively refused: {r}")
        r = invoke(fn, character, "UEFN", "High", TEST + "/Bad", "", False, TEST + "/BadCommon")
        check(f"{fn_name} refuses a common folder for UEFN", r.get("success") is False and
              r.get("error_code") == "BAD_COMMON_FOLDER", r)
        if retain:
            raise Uncertain(f"build_async (UEFN) was not definitively refused: {r}")
    check("refusals build nothing", assets(TEST + "/Bad") == [] and assets(TEST + "/BadCommon") == [],
          assets(TEST + "/Bad") + assets(TEST + "/BadCommon"))
    check("refusals queue nothing", status() == "not_requested", status())
    check("refusals leave the character closed for editing",
          not subsystem.is_object_added_for_editing(EAL.load_asset(character)), None)

    char_obj = EAL.load_asset(character)
    if not sub.try_add_object_to_edit(char_obj):
        raise RuntimeError(f"could not open {character} for editing")
    dna = unreal.ImportFromDNAParams()
    dna.import_whole_rig, dna.isolate_head_from_body = True, False
    rig = sub.import_from_face_dna(char_obj, DNA, dna)
    if rig != unreal.ImportErrorCode.SUCCESS:
        raise RuntimeError(f"import_from_face_dna returned {rig}")
    patched = call(obj.set_properties, character, '{"bHasHighResolutionTextures": true}')
    if patched.get("success") is not True:
        raise RuntimeError(f"set_properties failed: {patched}")
    can = {"can_build": sub.can_build_meta_human(char_obj, True)}
    check("character can build", can.get("can_build") is True, {"can_build": can, "rig": str(rig)})

    # A build with its own common folder.
    own = call(mh.build, character, "Cinematic", "Cinematic", TEST + "/Own", "", False, TEST + "/Own/Common")
    check("build with a common folder succeeds and names it", built(own, TEST + "/Own", TEST + "/Own/Common"),
          {k: own.get(k) for k in ("success", "exception", "error", "common_folder", "blueprints")})
    check("build with a common folder returns the Control Rig messages as strings",
          own.get("success") is True and messages(own) is not None, own.get("script_messages"))
    skel = mesh_skeletons(f"{TEST}/Own/{NAME}")
    check("build with a common folder uses its skeletons", skeletons_under(skel, TEST + "/Own/Common/"), skel)

    again = call(mh.build, character, "Cinematic", "Cinematic", TEST + "/Own", "", False, TEST + "/Own/Common")
    check("rebuild into the populated common folder succeeds", built(again, TEST + "/Own", TEST + "/Own/Common"),
          {k: again.get(k) for k in ("success", "exception", "error", "build_errors", "blueprints")})
    skel = mesh_skeletons(f"{TEST}/Own/{NAME}")
    check("rebuild still uses the common folder's skeletons", skeletons_under(skel, TEST + "/Own/Common/"), skel)

    # The Optimized pipeline also copies the shared assets into the common folder.
    opt = call(mh.build, character, "Optimized", "High", TEST + "/Opt", "", False, TEST + "/Opt/Common")
    check("Optimized build with a common folder succeeds and names it", built(opt, TEST + "/Opt", TEST + "/Opt/Common"),
          {k: opt.get(k) for k in ("success", "exception", "error", "build_errors", "common_folder", "blueprints")})
    skel = mesh_skeletons(f"{TEST}/Opt/{NAME}")
    check("Optimized build uses its common folder's skeletons", skeletons_under(skel, TEST + "/Opt/Common/"), skel)

    # Calls without a common folder: as before the argument existed.
    old = call(mh.build, character, "Cinematic", "Cinematic", TEST + "/Old", "")
    check("five-argument build builds with no common folder", built(old, TEST + "/Old", "") and
          "script_messages" not in old, {k: old.get(k) for k in ("success", "exception", "common_folder", "blueprints")})
    skel = mesh_skeletons(f"{TEST}/Old/{NAME}")
    check("five-argument build keeps the plugin's skeletons", skeletons_under(skel, PLUGIN_ROOT), skel)
    check("five-argument build creates no common folder", assets(TEST + "/Old/Common") == [], assets(TEST + "/Old/Common"))
    kw = call(mh.build, character, "Cinematic", "Cinematic", TEST + "/Kw", "", False, common_folder_path="")
    check("explicit empty common_folder_path keyword builds with no common folder", built(kw, TEST + "/Kw", ""),
          {k: kw.get(k) for k in ("success", "exception", "common_folder", "blueprints")})
    skel = mesh_skeletons(f"{TEST}/Kw/{NAME}")
    check("explicit empty common_folder_path keeps the plugin's skeletons", skeletons_under(skel, PLUGIN_ROOT), skel)
    check(f"{DEFAULT_COMMON} still absent after build", absent(DEFAULT_COMMON), assets(DEFAULT_COMMON)[:20])

    # A common folder holding an incompatible asset where a shared skeleton goes: the engine aborts the copy after
    # it has written the Blueprint.
    blocker = plant_conflict(TEST + "/Conflict/Common")
    conflict = call(mh.build, character, "Cinematic", "Cinematic", TEST + "/Conflict", "", False,
                    TEST + "/Conflict/Common")
    check("conflicting common folder returns BUILD_FAILED with the engine's errors",
          blocker is not None and conflict.get("success") is False and conflict.get("error_code") == "BUILD_FAILED" and
          names_conflict(conflict), {k: conflict.get(k) for k in ("success", "exception", "error_code", "error",
                                                                     "build_errors")})
    again = call(mh.build, character, "Cinematic", "Cinematic", TEST + "/Conflict", "", True, TEST + "/Conflict/Common")
    check("a failed build still runs the requested Blueprint restore", again.get("error_code") == "BUILD_FAILED" and
          isinstance(again.get("preserved"), list) and len(again["preserved"]) == 1 and
          isinstance(again["preserved"][0], dict), {k: again.get(k) for k in ("error_code", "preserved", "exception")})

    # build_async: the folder (given with a trailing slash) reaches the build and its status; then a conflict.
    plant_conflict(TEST + "/AsyncConflict/Common")
    queue = [("Async", TEST + "/Async/Common/"), ("AsyncConflict", TEST + "/AsyncConflict/Common")]
    deadline = time.time() + ASYNC_DEADLINE_S
    handle = None

    def start_next():
        name, common = queue[0]
        queued = submit_async(character, "Cinematic", "Cinematic", f"{TEST}/{name}", "", False, common)
        check(f"build_async queues ({name})", queued.get("success") is True, queued)
        if queued.get("success") is not True and retain:
            raise Uncertain(f"build_async ({name}) neither queued nor definitively refused: {queued}")
        return queued.get("success") is True

    def poll(_delta):
        global retain
        try:
            state = call(mh.get_build_status, character)
            st = state.get("status")
            if st in ("done", "failed") and "exception" not in state:
                retain = False  # confirmed terminal: the build is over
            if st in ("queued", "running") and "exception" not in state:
                if time.time() < deadline:
                    return
                retain = True  # timed out: the build may still run; keep the fixture, report, stop
                check(f"build_async ({queue[0][0]}) finishes before the deadline", False, state)
                queue.clear()
            elif st not in ("done", "failed") or "exception" in state:
                retain = True  # unknown outcome: no cleanup, no next build
                check(f"build_async ({queue[0][0]}) reports a terminal status", False, state)
                queue.clear()
            if not queue:
                raise StopIteration
            name, _common = queue.pop(0)
            if name == "Async":
                check("build_async finishes and reports its common folder", state.get("status") == "done" and
                      state.get("common_folder") == TEST + "/Async/Common" and
                      state.get("blueprints") == [f"{TEST}/Async/{NAME}/BP_{NAME}.BP_{NAME}"], state)
                check("build_async returns the Control Rig messages", messages(state) is not None,
                      state.get("script_messages"))
                skel_async = mesh_skeletons(f"{TEST}/Async/{NAME}")
                check("build_async uses its common folder's skeletons",
                      skeletons_under(skel_async, TEST + "/Async/Common/"), skel_async)
                check(f"{DEFAULT_COMMON} still absent after build_async", absent(DEFAULT_COMMON),
                      assets(DEFAULT_COMMON)[:20])
            else:
                check("build_async on a conflicting common folder fails with BUILD_FAILED",
                      state.get("status") == "failed" and state.get("error_code") == "BUILD_FAILED" and
                      names_conflict(state), state)
            if queue and start_next():
                return
        except StopIteration:
            pass
        except Uncertain as e:
            check("build_async outcome known", False, str(e)[:800])
        except Exception:
            retain = True
            check("async checks ran", False, traceback.format_exc()[-800:])
        try:
            unreal.unregister_slate_post_tick_callback(handle)
        except Exception:
            retain = True
            check("poll callback unregistered", False, traceback.format_exc()[-600:])
        finish()

    if start_next():
        try:
            handle = unreal.register_slate_post_tick_callback(poll)
        except Exception:
            retain = True  # a queued build nobody watches: uncertain
            check("poll callback registered", False, traceback.format_exc()[-600:])
            finish()
    else:
        finish()
except Uncertain as e:
    check("build_async outcome known", False, str(e)[:800])
    finish()
except Exception:
    check("test ran", False, traceback.format_exc()[-1500:])
    finish()
