// Copyright Buckley Builds LLC 2026 All Rights Reserved.

#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "UMetaHumanIdentityService.generated.h"

/**
 * MetaHuman Identity Service - "Mesh to MetaHuman" from captured footage or DNA.
 *
 * A MetaHuman Identity asset turns a neutral-expression frame of depth footage (an iPhone
 * Live Link Face take captured in MetaHuman Animator mode, ingested with
 * Epic's CaptureManagerIngestBlueprintLibrary.StartLiveLinkFaceIngest) into a conformed template mesh, then the
 * MetaHuman cloud service turns that into a rigged face (DNA). A prepared identity is required to
 * process DEPTH footage performances; it can also be imported into a MetaHuman Character
 * (unreal.MetaHumanCharacterEditorSubsystem.import_from_identity) to get a likeness.
 *
 * Monocular webcam video does not produce depth, so it cannot create an identity; use it for
 * MonoFootage performances instead.
 *
 * Python Usage:
 *   svc = unreal.MetaHumanIdentityService
 *   r = svc.create_identity_from_footage("/Game/MHA", "ID_Kevin", "/Game/MHA/Take01_FootageCaptureData", 120, 1, True, False)
 *   # MHA = "MetaHumanAnimatorScripting.MetaHumanAnimatorScriptingSubsystem"
 *   # poll until the gateLedger stage "AutoRigged" is bSatisfied:
 *   # await call_tool(MHA + ".InspectIdentity", identity={"refPath": "/Game/MHA/ID_Kevin.ID_Kevin"})
 *   # then MHA + ".PrepareIdentityForPerformance" (identity=...) trains the predictive solvers (needed for depth performances); save with AssetToolset.SaveAsset
 */
UCLASS(BlueprintType)
class VIBEMETAHUMANS_API UMetaHumanIdentityService : public UToolsetDefinition
{
	GENERATED_BODY()

public:
	/**
	 * Create an Identity from a depth Footage Capture Data asset: adds a Face part and a Neutral pose, promotes
	 * NeutralFrame, tracks it, conforms the template mesh, sets the body type index (1-6), then optionally sends the
	 * auto-rig request (async, needs Epic login) and/or trains the predictive solvers (only valid once DNA exists).
	 */
	UFUNCTION(BlueprintCallable, meta = (AICallable, AIAccessMode = "Write"), Category = "VibeMetaHumans|Identity")
	static FString CreateIdentityFromFootage(const FString& PackagePath, const FString& AssetName, const FString& CaptureDataPath, int32 NeutralFrame, int32 BodyTypeIndex = 1, bool bRequestAutoRig = true, bool bPrepareForPerformance = false);

	/** Create an Identity from a .dna file and its brows .json (required by the engine import), save it with its generated meshes, and optionally prepare it for performance. */
	UFUNCTION(BlueprintCallable, meta = (AICallable, AIAccessMode = "Write"), Category = "VibeMetaHumans|Identity")
	static FString CreateIdentityFromDna(const FString& PackagePath, const FString& AssetName, const FString& DnaFilePath, const FString& BrowsJsonPath, bool bPrepareForPerformance = true);



};
