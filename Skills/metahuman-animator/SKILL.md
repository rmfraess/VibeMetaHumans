---
name: metahuman-animator
display_name: MetaHuman Animator (offline facial animation)
description: Turn footage or audio into MetaHuman facial animation, and play it in a game (a face AnimBP with a slot, blinks added to baked clips), with unreal.MetaHumanAnimatorService - ingest a webcam/DSLR video, an iPhone Live Link Face take or a take archive into Footage Capture Data (Epic CaptureManagerIngestBlueprintLibrary), build and auto-rig an Identity from a neutral frame (Mesh to MetaHuman), create MonoFootage / DepthFootage / Audio Performances, process and export an AnimSequence (Epic MetaHumanAnimatorScriptingSubsystem) or LevelSequence onto a MetaHuman. Use for "animate the face from this video/phone take/voice line".
vibeue_classes:
  - MetaHumanAnimatorService
unreal_classes:
  - UMetaHumanPerformance
  - UMetaHumanIdentity
  - UFootageCaptureData
  - UMetaHumanPerformanceExportUtils
keywords:
  - metahuman animator
  - facial animation
  - webcam
  - live link face take
  - identity
  - mesh to metahuman
  - audio driven animation
  - lip sync
  - export anim sequence
  - face anim blueprint
  - blinks
  - head snap
---

# MetaHuman Animator (offline facial animation)

```python
import json, unreal
anim = unreal.MetaHumanAnimatorService
# Epic AI tools (inside execute_python): await call_tool("<Toolset.Full.Name>.<Tool>", camelCaseParam=value)
CM  = "CaptureManagerIngestBlueprint.CaptureManagerIngestBlueprintLibrary"     # ingest
MHA = "MetaHumanAnimatorScripting.MetaHumanAnimatorScriptingSubsystem"        # Identity, solve, export
INS = "CaptureManagerToolset.CaptureManagerInspectionTools"
```

Ingest, Identity, solving and AnimSequence export are Epic's own tools. The `MHA` tools belong to the MetaHuman
Animator plugin (required by this one), which also enables Capture Manager Editor, the owner of the `CM` tools.
`INS` needs `CaptureManagerToolset` (included in `AllMetaHumanToolsets`) and `ObjectToolset` needs `EditorToolset`
(included in `AllToolsets`): optional dependencies the project must enable. This service keeps Performance creation,
configuration, Level Sequence export and the face clip helpers.

## Choose the route by input

| Input | Ingest tool (on `CM`) | Identity | Performance input |
|---|---|---|---|
| Webcam / DSLR / phone video | `StartMonoVideoIngest(videoFilePath, audioFilePath, slate, takeNumber)` | none | `MonoFootage` |
| Live Link Face take with depth | `StartLiveLinkFaceIngest(takeDirectoryPath)` | prepared | `DepthFootage` |
| `.cptake` archive | `StartTakeArchiveIngest(takeArchivePath)` | depends on contents | as appropriate |
| SoundWave asset | none | none | `Audio` |

`ScanForTakes(searchDirectory)` on `CM` finds takes and returns synchronously; check `bTruncated`. ARKit-mode
takes have no depth and use the MonoFootage route.

## Workflow

1. Ingest footage with the matching `CM` tool. Ingest starts are asynchronous: `await call_tool(...)` and use the
   returned `captureDataAssetPath["refPath"]`, not a guessed path. Good video has a well-lit, forward-facing face.
2. For depth, build an Identity with the `MHA` tools, in order:
   `CreateIdentityFromFootage(captureData, bAddTeethPose, outputLocation)` →
   `PromoteAndTrackFrame(identity, poseType, frameNumber, bIsFrontView)` (`poseType` `Neutral`; ask the user for the
   frame and whether it is frontal; mark exactly one neutral frame as front view) → `ConformIdentityFace(identity)` → `GenerateIdentityRig(identity)` →
   `PrepareIdentityForPerformance(identity)`. Await each one; a failure fails the call with a labelled error. Each
   returns `identity`, `identityAssetPath` and a `gateLedger` (`stage`, `bSatisfied`, `blockingReason`);
   `PromoteAndTrackFrame` nests them under `base`; check its top-level `bHasValidContourData`.
   `InspectIdentity(identity)` reads that ledger from an existing asset. Rig generation fits the teeth itself when a
   Teeth pose has a tracked frame: call `FitIdentityTeeth` only to re-fit or for a pose tracked later, then prepare
   again (it discards the trained solvers). To seed a character from the Identity, use the native
   `unreal.MetaHumanCharacterEditorSubsystem.import_from_identity` in an acquired edit session.
   Identity auto-rig requires Epic login; `unreal.MetaHumanIdentity.log_in_to_auto_rig_service` is
   an instance method on the loaded Identity.
3. Create, configure and solve in one call. For footage, `InspectFootageForPerformance(footage)` first (check
   `errorCode`, `errorMessage`, `nextAction`), then `GenerateAnimationFromFootage(footage, params, outputLocation)`:
   pick `params.inputType` from the inspection and copy its `frameRange` to `params.processingFrameRange`.
   MonoFootage and DepthFootage need `params.cameraIndex` (a `views[].index`) unless the footage has one view;
   DepthFootage also needs `params.identity`. For audio, `GenerateAnimationFromAudio(audio, params, outputLocation)`
   (`mood`, `moodIntensity` and `outputControls` MouthOnly/FullFace are in `params`). `outputLocation` is
   `{packagePath, assetName}`. Both are async with no success flag (a failure fails the call): read
   `animationDataStatus` and `diagnostics`, and reuse `performanceAssetPath["refPath"]` instead of re-running. To
   re-solve an existing Performance with overrides, use `ProcessPerformance(performance, params)`.
4. To create a blank Performance without solving it: `f = unreal.MetaHumanPerformanceFactoryNew()`,
   `p = unreal.AssetToolsHelpers.get_asset_tools().create_asset('Perf_x', '/Game/MHA', unreal.MetaHumanPerformance, f)`,
   then set `input_type` / `audio` with `p.set_editor_property`. Edit settings with
   `EditorToolset.ObjectToolset.SetProperties` and read them back with `GetProperties`.
   `GetProcessingReadiness(performance)` says whether it can process and why not. No tool says whether a pipeline is
   running: use `p.is_processing()`, `p.can_export_animation()` and `p.diagnostics_indicates_processing_issue()`;
   `unreal.MetaHumanPerformance.cancel_pipeline` cancels a running pipeline on the loaded asset.
5. Export with `ExportPerformanceAnimationSequence(performance, options)`, synchronous: `options.assetPath` (folder)
   and `options.assetName`; it never overwrites, and returns `bCompleted`, `errorCode`, `errorMessage`,
   `nextAction` and `animationSequencePath`. A face-only export binds the face archetype skeleton unless
   `options.targetSkeletonOrSkeletalMesh` is set; a built MetaHuman's Face component can play it. For a Level
   Sequence use `unreal.MetaHumanPerformanceExportUtils.export_level_sequence` (inspect its settings object first).
   Open results with `unreal.get_editor_subsystem(unreal.AssetEditorSubsystem).open_editor_for_assets`.

Audio to AnimSequence:

```python
r = await call_tool(MHA + ".GenerateAnimationFromAudio", audio=unreal.load_asset("/Game/Audio/VO_line01"),
    params={"mood": "Neutral"}, outputLocation={"packagePath": "/Game/MHA", "assetName": "PERF_line01"})
assert r["animationDataStatus"] == "Produced", (r["animationDataStatus"], r["diagnostics"])   # PartiallyProduced: report it, export only if it suits
x = await call_tool(MHA + ".ExportPerformanceAnimationSequence",
    performance=unreal.load_asset(r["performanceAssetPath"]["refPath"]),
    options={"assetPath": "/Game/Anims/Face", "assetName": "FA_line01"})
assert x["bCompleted"], (x["errorCode"], x["errorMessage"], x["nextAction"])
```

Tool schemas: `import vibeue`, then `print(vibeue.get_toolset_schema(name))` with a full toolset name from above.

## Face clips in a game (baked lip sync)

```python
# a face AnimBP that can play clips: copy pose from the body + DefaultSlot below FACIAL_C_FacialRoot + HeadControlSwitch x 0
r = json.loads(anim.create_face_anim_blueprint("/Game/Anim", "ABP_Face_Slot", "", "", "DefaultSlot"))   # 4th arg: optional looping blink clip
# set it on every built Blueprint (and again after every rebuild)
unreal.MetaHumanWardrobeService.post_build_fixup("/Game/MetaHumans/Vale/BP_Vale", json.dumps({"face_anim_class": r["anim_blueprint"]}), False)
# blinks: audio-driven bakes barely blink (curves peaked at 0.05); a blink every 2.8-4.2 s where the clip has none
print(json.loads(anim.add_blinks("/Game/Anims/Face", 2.8, 4.2, True, '{"name_prefix": "FA_"}')))   # dry run: planned times
anim.add_blinks("/Game/Anims/Face", 2.8, 4.2, False, '{"name_prefix": "FA_", "save": true}')
```

- Play a line with `PlaySlotAnimationAsDynamicMontage(clip, "DefaultSlot", ...)` on the Face component's anim instance and
  start the voice with it. Log an error when there is no anim instance; never fall back to `PlayAnimation` (single-node
  mode destroys the AnimBP instance for the line and a seated character's head drops off the neck).
- `add_blinks` is deterministic per asset name (a re-run adds nothing) and keeps the clip's own blinks (>= 0.6). Curve
  names come back lowercased from bakes; the tool matches case-insensitively.
- For blinks in the silence between lines pass a looping blink-only clip as `BlinkLoopAnimPath`: it is blended over the
  face by max curve value. One shared loop blinks every character in phase.
- Bake offline, do not solve at run time: the realtime solver models are 318 MB of cook (see
  `/Skills/VibeMetaHumans/metahuman-shipping`). Verify each bake: clip length within 0.1 s of the audio, and
  `CTRL_expressions_jawOpen` peaking above 0.3.

## Gotchas

- Capture data assets land under `/Game/MHA` style folders chosen by Capture Manager settings; the
  ingest result's `captureDataAssetPath` gives the real path, use it.
- One performance processes at a time. Check the async result and `p.is_processing()` after a timeout
  rather than starting the operation again.
- An Identity must be prepared before a DepthFootage performance can process: `InspectIdentity`'s `gateLedger`
  stages `AutoRigged` and `PerformanceReady` must both be `bSatisfied`.
- Epic's own sample scripts use mood names like `HAPPY`; the 5.8 enum names are `Happiness`,
  `Sadness`, etc. The service accepts enum names case-insensitively.
- **Face clips played as montages do not show on the plugin's face AnimBP.** `/MetaHumanCharacter/Face/ABP_Face`
  is CopyPoseFromMesh only, with no Slot node, so a face AnimSequence played on a slot (`PlaySlotAnimationAsDynamicMontage`,
  a sequencer slot track) is silently ignored: voice plays, face still. `create_face_anim_blueprint` makes one that
  works; a plain Slot after the copy is wrong too (an exported clip is a root plus ~260 curves: it snapped head and
  neck to the reference pose), so the slot is blended in below `FACIAL_C_FacialRoot` with curves overriding.
- **Exported head movement snaps the head.** In `ABP_Face_PostProcess`, `HeadControlSwitch` is an on/off gate for
  the head-movement IK (0.35 = off, no blend); when on, it snaps the head to the archetype pose (about 4.4 cm forward
  and down on one character). Scaling HeadYaw/Pitch/Translation does not remove that offset: the AnimBP from
  `create_face_anim_blueprint` multiplies `HeadControlSwitch` by 0 (what shipped). Exporting without head movement is
  the other route (not tried in the jam).
- **A rebuild resets the Face anim class** to the plugin's ABP_Face: `post_build_fixup` with `face_anim_class`.
- An AnimGraph node's `show_pin_for_properties` cannot be applied from Python (no ReconstructNode; set_editor_property
  does not fire the PostEditChange). Use node property maps such as ModifyCurve's `curve_map`.
- **Never duplicate an engine-plugin AnimBP into /Game as a test fixture** (e.g. `ABP_MH_LiveLink`, `ABP_Face`).
  Deleting the copy runs ForceDeleteObjects, which cannot unload a package that references MetaHuman Control Rig
  classes, and the editor then fatals on a `RigVMHost` cast. Build fixtures from a minimal AnimBP you create.
- Engine-level reference: UnrealEngineSkills `ue-metahuman-animator`.
