"""Editable display translations for messages produced by the packaged bridge.

The left-hand text identifies the bridge response; edit only the right-hand
text. Preserve {value1}, {value2}, and {detail} placeholders in translations.
Unknown errors from Blender, the OS, or third-party libraries remain unchanged.
"""

import re as _re
import string as _string

# Complete, fixed messages. The left-hand strings are bridge protocol values.
BRIDGE_EXACT_MESSAGES = {
    # TextureBrowser.cs and Program.cs
    'The texture request failed. Check the game profile and package configuration.': 'The texture request failed. Check the game profile and package configuration.',
    'Volume LUT thumbnails are unavailable; load the LUT to use it.': 'Volume LUT thumbnails are unavailable; load the LUT to use it.',
    # Program.cs
    'A character-family searchPath is required to avoid scanning every game asset.': 'A character-family searchPath is required to avoid scanning every game asset.',
    # DestructionGeometryExporter.cs
    'A collection triangle spans different rigid transforms.': 'A collection triangle spans different rigid transforms.',
    # AclDecompressor.cs
    'ACL clip has no samples or no bones.': 'ACL clip has no samples or no bones.',
    # GenericProfileTest.cs
    'AES key is invalid: use 64 hexadecimal digits, optionally prefixed with 0x.': 'AES key is invalid: use 64 hexadecimal digits, optionally prefixed with 0x.',
    # GenericAnimationDecoder.cs
    'Additive bases on a different bone hierarchy require retargeting.': 'Additive bases on a different bone hierarchy require retargeting.',
    # GenericAnimationDecoder.cs
    'Additive clip has no valid reference pose.': 'Additive clip has no valid reference pose.',
    # GenericAnimationDecoder.cs
    'Additive reference Skeleton is unavailable.': 'Additive reference Skeleton is unavailable.',
    # GenericAnimationDecoder.cs
    'Additive reference animation is unavailable.': 'Additive reference animation is unavailable.',
    # GenericProfileTest.cs
    'An AES key is needed: encrypted packages or files are locked.': 'An AES key is needed: encrypted packages or files are locked.',
    # Program.cs
    'Animation does not resolve a USkeleton.': 'Animation does not resolve a USkeleton.',
    # Program.cs
    'Animation index request has no skeletonAssetPath.': 'Animation index request has no skeletonAssetPath.',
    # Program.cs
    'Asset request has no assetPath.': 'Asset request has no assetPath.',
    # Program.cs
    'BNM package has no SQEX_BonamikAsset export.': 'BNM package has no SQEX_BonamikAsset export.',
    # Program.cs
    'CUE4Parse did not produce an animation sequence.': 'CUE4Parse did not produce an animation sequence.',
    # GenericAnimationDecoder.cs
    'Cannot rebase an additive clip with zero reference scale.': 'Cannot rebase an additive clip with zero reference scale.',
    # RebirthCollisionGeometry.cs
    'Collision asset exceeds the geometry limit.': 'Collision asset exceeds the geometry limit.',
    # GenericProfileTest.cs
    'Configured Oodle library does not exist.': 'Configured Oodle library does not exist.',
    # RebirthCollisionGeometry.cs
    'Convex index exceeds the vertex count.': 'Convex index exceeds the vertex count.',
    # RebirthCollisionGeometry.cs
    'Cooked geometry count exceeds its limit.': 'Cooked geometry count exceeds its limit.',
    # Program.cs
    'Could not decode the IoStore export-bundle table.': 'Could not decode the IoStore export-bundle table.',
    # Program.cs
    'Could not find a Paks directory beneath the supplied game directory.': 'Could not find a Paks directory beneath the supplied game directory.',
    # GenericTextureExporter.cs
    'Cubemap must contain exactly six complete square faces.': 'Cubemap must contain exactly six complete square faces.',
    # GenericAnimationDecoder.cs
    'Cyclic additive animation reference.': 'Cyclic additive animation reference.',
    # DestructionGeometryExporter.cs
    'Cyclic collection transform hierarchy.': 'Cyclic collection transform hierarchy.',
    # DestructionGeometryExporter.cs
    'DestructibleMesh has no readable intact root-chunk faces.': 'DestructibleMesh has no readable intact root-chunk faces.',
    # RebirthCollisionGeometry.cs
    'Empty triangle mesh.': 'Empty triangle mesh.',
    # GenericProfileTest.cs
    'Encrypted asset data could not be verified. The AES key may be invalid; also check the compression library and game version.': 'Encrypted asset data could not be verified. The AES key may be invalid; also check the compression library and game version.',
    # GenericProfileTest.cs
    'Encrypted asset data needs an AES key.': 'Encrypted asset data needs an AES key.',
    # GenericProfileTest.cs
    'Encrypted packages remain locked. The AES key may be invalid or additional package keys may be needed.': 'Encrypted packages remain locked. The AES key may be invalid or additional package keys may be needed.',
    # RebirthTextureHashes.cs
    'Expected a Rebirth IoStore package.': 'Expected a Rebirth IoStore package.',
    # Program.cs
    'Expected an End/Content asset path.': 'Expected an End/Content asset path.',
    # Program.cs
    'FF7 section-to-LOD mapping is invalid.': 'FF7 section-to-LOD mapping is invalid.',
    # Program.cs
    'Flattened StaticMesh bulk-buffer ranges overlap or exceed the payload.': 'Flattened StaticMesh bulk-buffer ranges overlap or exceed the payload.',
    # Program.cs
    'Flattened StaticMesh vertex buffers exceed the bulk payload.': 'Flattened StaticMesh vertex buffers exceed the bulk payload.',
    # DestructionGeometryExporter.cs
    'GeometryCollection face streams disagree.': 'GeometryCollection face streams disagree.',
    # DestructionGeometryExporter.cs
    'GeometryCollection has no index buffer.': 'GeometryCollection has no index buffer.',
    # DestructionGeometryExporter.cs
    'GeometryCollection has no readable conventional surfaces; Nanite-only collections require a separate decoder.': 'GeometryCollection has no readable conventional surfaces; Nanite-only collections require a separate decoder.',
    # DestructionGeometryExporter.cs
    'GeometryCollection has no readable transform collection.': 'GeometryCollection has no readable transform collection.',
    # DestructionGeometryExporter.cs
    'GeometryCollection has no visible rest faces.': 'GeometryCollection has no visible rest faces.',
    # UHifiRushStaticMesh.cs
    'Hi-Fi Rush StaticMesh data exceeded its export boundary.': 'Hi-Fi Rush StaticMesh data exceeded its export boundary.',
    # UHifiRushStaticMesh.cs
    "Hi-Fi Rush's optional BodySetup reader requires cooked UE4.27 mesh data.": "Hi-Fi Rush's optional BodySetup reader requires cooked UE4.27 mesh data.",
    # NaniteMeshExporter.cs
    'Incomplete Nanite dependency vertex.': 'Incomplete Nanite dependency vertex.',
    # Program.cs
    'Inline SkeletalMesh has no index stream.': 'Inline SkeletalMesh has no index stream.',
    # RebirthCollisionExporter.cs
    'Instanced collision geometry exceeds the asset limit.': 'Instanced collision geometry exceeds the asset limit.',
    # NaniteMeshExporter.cs
    'Invalid Nanite dependency UV count.': 'Invalid Nanite dependency UV count.',
    # NaniteMeshExporter.cs
    'Invalid Nanite triangle/cache limits.': 'Invalid Nanite triangle/cache limits.',
    # DestructionGeometryExporter.cs
    'Invalid collection face index.': 'Invalid collection face index.',
    # DestructionGeometryExporter.cs
    'Invalid collection material index.': 'Invalid collection material index.',
    # DestructionGeometryExporter.cs
    'Invalid collection parent.': 'Invalid collection parent.',
    # DestructionGeometryExporter.cs
    'Invalid collection rest rotation.': 'Invalid collection rest rotation.',
    # DestructionGeometryExporter.cs
    'Invalid collection vertex bone.': 'Invalid collection vertex bone.',
    # RebirthCollisionGeometry.cs
    'Invalid convex counts.': 'Invalid convex counts.',
    # RebirthCollisionGeometry.cs
    'Invalid convex edge count.': 'Invalid convex edge count.',
    # RebirthCollisionGeometry.cs
    'Invalid convex polygon references.': 'Invalid convex polygon references.',
    # DestructionGeometryExporter.cs
    'Invalid geometry-collection section range.': 'Invalid geometry-collection section range.',
    # RebirthCollisionGeometry.cs
    'Invalid heightfield dimensions.': 'Invalid heightfield dimensions.',
    # BinaryGeometryExporter.cs
    'Invalid mesh index.': 'Invalid mesh index.',
    # BinaryGeometryExporter.cs
    'Invalid skin influence.': 'Invalid skin influence.',
    # Program.cs
    'KDI package has no exports.': 'KDI package has no exports.',
    # LandscapeExporter.cs
    'Landscape has no readable height texture.': 'Landscape has no readable height texture.',
    # LandscapeExporter.cs
    'Landscape height atlas region is outside the stored mip.': 'Landscape height atlas region is outside the stored mip.',
    # LandscapeExporter.cs
    'Landscape layer references an invalid weight texture/channel.': 'Landscape layer references an invalid weight texture/channel.',
    # Program.cs
    'Landscape object identity does not match the requested component.': 'Landscape object identity does not match the requested component.',
    # Program.cs
    'Landscape request needs a full component object path.': 'Landscape request needs a full component object path.',
    # Program.cs
    'Landscape request needs an output directory.': 'Landscape request needs an output directory.',
    # LandscapeExporter.cs
    'Landscape weight texture is smaller than its component.': 'Landscape weight texture is smaller than its component.',
    # Program.cs
    'Legacy StaticMesh indices exceed the bulk payload.': 'Legacy StaticMesh indices exceed the bulk payload.',
    # GenericAnimationDecoder.cs
    'LocalAnimFrame additive bases are not supported by the generic importer yet.': 'LocalAnimFrame additive bases are not supported by the generic importer yet.',
    # GenericProfileTest.cs
    'Mappings (.usmap) file parsed. Compatibility will be checked while reading a mesh.': 'Mappings (.usmap) file parsed. Compatibility will be checked while reading a mesh.',
    # GenericProfileTest.cs
    'Mappings (.usmap) worked for this unversioned skeletal mesh.': 'Mappings (.usmap) worked for this unversioned skeletal mesh.',
    # BinaryGeometryExporter.cs
    'Mismatched skin-weight vertex count.': 'Mismatched skin-weight vertex count.',
    # BinaryGeometryExporter.cs
    'Mismatched triangle count.': 'Mismatched triangle count.',
    # LandscapeExporter.cs
    'More than 256 Landscape layer allocations.': 'More than 256 Landscape layer allocations.',
    # BinaryGeometryExporter.cs
    'More than eight UV channels.': 'More than eight UV channels.',
    # NaniteMeshExporter.cs
    'Nanite assemblies need assembly-instance reconstruction; this static surface decoder cannot flatten them safely.': 'Nanite assemblies need assembly-instance reconstruction; this static surface decoder cannot flatten them safely.',
    # NaniteMeshExporter.cs
    'Nanite cluster geometry counts do not match its header.': 'Nanite cluster geometry counts do not match its header.',
    # NaniteMeshExporter.cs
    'Nanite material sections do not cover the decoded triangle stream.': 'Nanite material sections do not cover the decoded triangle stream.',
    # NaniteMeshExporter.cs
    'Nanite mesh exceeds the supported eight UV sets.': 'Nanite mesh exceeds the supported eight UV sets.',
    # NaniteMeshExporter.cs
    'Nanite page dependencies contain a cycle.': 'Nanite page dependencies contain a cycle.',
    # NaniteMeshExporter.cs
    'Nanite page dependency is invalid.': 'Nanite page dependency is invalid.',
    # NaniteMeshExporter.cs
    'Nanite page dependency range is invalid.': 'Nanite page dependency range is invalid.',
    # NaniteMeshExporter.cs
    'Nanite reference spilling requires rigid triangle clusters.': 'Nanite reference spilling requires rigid triangle clusters.',
    # NaniteMeshExporter.cs
    'Nanite triangle references an invalid vertex.': 'Nanite triangle references an invalid vertex.',
    # NaniteMeshExporter.cs
    'Nanite vertex has a non-finite tangent.': 'Nanite vertex has a non-finite tangent.',
    # NaniteMeshExporter.cs
    'Nanite vertex has a zero normal.': 'Nanite vertex has a zero normal.',
    # NaniteMeshExporter.cs
    'Nanite vertex has missing UV channels.': 'Nanite vertex has missing UV channels.',
    # NaniteMeshExporter.cs
    'Nanite vertex has non-finite UV coordinates.': 'Nanite vertex has non-finite UV coordinates.',
    # NaniteMeshExporter.cs
    'Nanite vertex reference or attributes were not fully resolved.': 'Nanite vertex reference or attributes were not fully resolved.',
    # NaniteMeshExporter.cs
    "Native Nanite geometry exceeds Blender's 32-bit loop index range.": "Native Nanite geometry exceeds Blender's 32-bit loop index range.",
    # NaniteMeshExporter.cs
    "Native Nanite geometry exceeds Blender's 32-bit vertex index range.": "Native Nanite geometry exceeds Blender's 32-bit vertex index range.",
    # Program.cs
    'Native Nanite geometry-collection decoding is not implemented; select Auto or Fallback for conventional rest surfaces.': 'Native Nanite geometry-collection decoding is not implemented; select Auto or Fallback for conventional rest surfaces.',
    # Program.cs
    'Native Nanite import needs a geometryOutput directory for binary streams.': 'Native Nanite import needs a geometryOutput directory for binary streams.',
    # RebirthTextureHashes.cs
    'No Rebirth asset packages were mounted.': 'No Rebirth asset packages were mounted.',
    # GenericProfileTest.cs
    'No encrypted data was verified; the supplied AES key remains untested.': 'No encrypted data was verified; the supplied AES key remains untested.',
    # NaniteMeshExporter.cs
    'No finest Nanite triangle clusters were recovered.': 'No finest Nanite triangle clusters were recovered.',
    # GenericProfileTest.cs
    'No package containers could be read. Check the folder, game version, AES key and compression library.': 'No package containers could be read. Check the folder, game version, AES key and compression library.',
    # Program.cs
    'No package files were mounted. Check the package folder, profile, AES key, and compression library.': 'No package files were mounted. Check the package folder, profile, AES key, and compression library.',
    # TextureBrowser.cs
    'No packages were mounted. Check the game folder, profile, AES key, and compression library.': 'No packages were mounted. Check the game folder, profile, AES key, and compression library.',
    # GenericUnreal.cs
    "No pak or IoStore containers found. Choose the folder containing the game's .pak or .utoc files.": "No pak or IoStore containers found. Choose the folder containing the game's .pak or .utoc files.",
    # TextureBrowser.cs
    'No readable texture pixels for this preview.': 'No readable texture pixels for this preview.',
    # RebirthTextureHashes.cs
    'No texture hashes could be read. Check the Rebirth mappings and Oodle library.': 'No texture hashes could be read. Check the Rebirth mappings and Oodle library.',
    # TextureBrowser.cs
    'No textures could be indexed. Check the game profile, mappings, AES key, and compression library.': 'No textures could be indexed. Check the game profile, mappings, AES key, and compression library.',
    # RebirthCollisionExporter.cs
    'Non-finite collision shape transform.': 'Non-finite collision shape transform.',
    # RebirthCollisionGeometry.cs
    'Non-finite cooked geometry coordinate.': 'Non-finite cooked geometry coordinate.',
    # DestructionGeometryExporter.cs
    'Non-finite destruction geometry.': 'Non-finite destruction geometry.',
    # RebirthCollisionGeometry.cs
    'Only little-endian cooked records are supported.': 'Only little-endian cooked records are supported.',
    # Program.cs
    'Oodle DLL was not found.': 'Oodle DLL was not found.',
    # GenericUnreal.cs
    'Package contains no matching material export.': 'Package contains no matching material export.',
    # Program.cs
    'Package contains no supported AnimSequence. Montages, composites, and animation blueprints are not standalone clips.': 'Package contains no supported AnimSequence. Montages, composites, and animation blueprints are not standalone clips.',
    # Program.cs
    'Package does not contain a MaterialInstance export.': 'Package does not contain a MaterialInstance export.',
    # Program.cs
    'Package does not contain a Remake UAnimSequence export.': 'Package does not contain a Remake UAnimSequence export.',
    # Program.cs
    'Package does not contain a SkeletalMesh export.': 'Package does not contain a SkeletalMesh export.',
    # Program.cs
    'Package does not contain a Skeleton or SkeletalMesh export.': 'Package does not contain a Skeleton or SkeletalMesh export.',
    # Program.cs
    'Package does not contain a Texture2D export.': 'Package does not contain a Texture2D export.',
    # Program.cs
    'Package does not contain a UAnimSequence export.': 'Package does not contain a UAnimSequence export.',
    # Program.cs
    'Package does not contain a conventional UAnimSequence export.': 'Package does not contain a conventional UAnimSequence export.',
    # Program.cs
    'Package has no SkeletalMesh export.': 'Package has no SkeletalMesh export.',
    # Program.cs
    'Raw request has no output path.': 'Raw request has no output path.',
    # Program.cs
    'Rebirth StaticMesh import requires an IoStore package.': 'Rebirth StaticMesh import requires an IoStore package.',
    # Program.cs
    'Rebirth mesh usage requires an IoStore package.': 'Rebirth mesh usage requires an IoStore package.',
    # Program.cs
    'Remake animation has no compressed byte stream.': 'Remake animation has no compressed byte stream.',
    # GenericUnreal.cs
    'Several game package folders were found. Choose the intended Content/Paks folder directly.': 'Several game package folders were found. Choose the intended Content/Paks folder directly.',
    # DestructionGeometryExporter.cs
    'Singular collection rest transform.': 'Singular collection rest transform.',
    # Program.cs
    'SkeletalMesh color stream does not match its vertex stream.': 'SkeletalMesh color stream does not match its vertex stream.',
    # Program.cs
    'SkeletalMesh has no importable Rebirth LOD.': 'SkeletalMesh has no importable Rebirth LOD.',
    # Program.cs
    'SkeletalMesh has no importable conventional LOD.': 'SkeletalMesh has no importable conventional LOD.',
    # Program.cs
    'SkeletalMesh has no inline render-section data.': 'SkeletalMesh has no inline render-section data.',
    # GenericProfileTest.cs
    'SkeletalMesh has no readable conventional geometry LOD.': 'SkeletalMesh has no readable conventional geometry LOD.',
    # Program.cs
    'SkeletalMesh has no supported inline Rebirth LOD.': 'SkeletalMesh has no supported inline Rebirth LOD.',
    # Program.cs
    'SkeletalMesh has vertices outside all render sections.': 'SkeletalMesh has vertices outside all render sections.',
    # Program.cs
    'SkeletalMesh inline geometry has invalid vertex references.': 'SkeletalMesh inline geometry has invalid vertex references.',
    # Program.cs
    'SkeletalMesh inline payload contains a degenerate tangent direction.': 'SkeletalMesh inline payload contains a degenerate tangent direction.',
    # Program.cs
    'SkeletalMesh inline payload contains a degenerate tangent frame.': 'SkeletalMesh inline payload contains a degenerate tangent frame.',
    # Program.cs
    'SkeletalMesh inline payload has no render geometry.': 'SkeletalMesh inline payload has no render geometry.',
    # Program.cs
    'SkeletalMesh inline section index ranges are invalid.': 'SkeletalMesh inline section index ranges are invalid.',
    # Program.cs
    'SkeletalMesh inline vertex streams have inconsistent lengths.': 'SkeletalMesh inline vertex streams have inconsistent lengths.',
    # Program.cs
    'StaticMesh bulk payload range is invalid.': 'StaticMesh bulk payload range is invalid.',
    # Program.cs
    "StaticMesh could not be decoded as either Rebirth's updated flattened ": "StaticMesh could not be decoded as either Rebirth's updated flattened ",
    # Program.cs
    'StaticMesh has no cooked render data.': 'StaticMesh has no cooked render data.',
    # Program.cs
    'StaticMesh has no importable conventional LOD.': 'StaticMesh has no importable conventional LOD.',
    # Program.cs
    'StaticMesh index data is unavailable.': 'StaticMesh index data is unavailable.',
    # Program.cs
    'StaticMesh position data is unavailable.': 'StaticMesh position data is unavailable.',
    # Program.cs
    'StaticMesh render data is unavailable. Packed layouts require ': 'StaticMesh render data is unavailable. Packed layouts require ',
    # Program.cs
    'StaticMesh vertex attributes are unavailable.': 'StaticMesh vertex attributes are unavailable.',
    # LandscapeExporter.cs
    'Terrain texture has no stored mip: ': 'Terrain texture has no stored mip: ',
    # LandscapeExporter.cs
    'Terrain texture is not a supported RGBA8 image: ': 'Terrain texture is not a supported RGBA8 image: ',
    # LandscapeExporter.cs
    'Terrain texture region is out of range.': 'Terrain texture region is out of range.',
    # LandscapeExporter.cs
    "Terrain texture's full cooked resolution is unavailable: ": "Terrain texture's full cooked resolution is unavailable: ",
    # Program.cs
    'Texture hash generation requires Rebirth.': 'Texture hash generation requires Rebirth.',
    # Program.cs
    'Texture hash generation requires an output CSV path.': 'Texture hash generation requires an output CSV path.',
    # Program.cs
    'Texture request has no ddsOutput.': 'Texture request has no ddsOutput.',
    # GenericProfileTest.cs
    'The .usmap file parses, but skeletal mesh properties could not be read. It may belong to another game/build; also check the selected game version.': 'The .usmap file parses, but skeletal mesh properties could not be read. It may belong to another game/build; also check the selected game version.',
    # GenericProfileTest.cs
    "The AES key could not decrypt asset data; check the key for this game's packages.": "The AES key could not decrypt asset data; check the key for this game's packages.",
    # GenericProfileTest.cs
    'The file contains no property mappings.': 'The file contains no property mappings.',
    # InstanceTransformExporter.cs
    'The instance stream is complete.': 'The instance stream is complete.',
    # NaniteMeshExporter.cs
    'The mesh has no Nanite resources.': 'The mesh has no Nanite resources.',
    # NaniteMeshExporter.cs
    'The mesh has no stored Nanite pages.': 'The mesh has no stored Nanite pages.',
    # Program.cs
    'The mesh is not an IoStore package.': 'The mesh is not an IoStore package.',
    # Program.cs
    'The package contains no USkeletalMesh export.': 'The package contains no USkeletalMesh export.',
    # Program.cs
    'The package contains no UStaticMesh export.': 'The package contains no UStaticMesh export.',
    # Program.cs
    'The package has no Rebirth CollisionAsset export.': 'The package has no Rebirth CollisionAsset export.',
    # Program.cs
    'The package has no UAsset payload.': 'The package has no UAsset payload.',
    # TextureBrowser.cs
    'The recovered texture format cannot be previewed: ': 'The recovered texture format cannot be previewed: ',
    # Program.cs
    'The selected asset is not a VolumeTexture.': 'The selected asset is not a VolumeTexture.',
    # TextureBrowser.cs
    'The selected texture object is missing from its package.': 'The selected texture object is missing from its package.',
    # GenericUnreal.cs
    "The target Skeleton is not present in this game's mounted packages.": "The target Skeleton is not present in this game's mounted packages.",
    # TextureBrowser.cs
    'The texture index is not running.': 'The texture index is not running.',
    # TextureBrowser.cs
    'The texture object does not belong to the selected package.': 'The texture object does not belong to the selected package.',
    # TextureBrowser.cs
    'The texture preview could not be resized.': 'The texture preview could not be resized.',
    # TextureBrowser.cs
    'The texture preview pixels could not be read.': 'The texture preview pixels could not be read.',
    # Program.cs
    'This LUT loader currently supports 32 × 32 × 32 PF_FloatRGBA volumes with a readable first mip.': 'This LUT loader currently supports 32 × 32 × 32 PF_FloatRGBA volumes with a readable first mip.',
    # NaniteMeshExporter.cs
    'This Nanite resource contains skinned, voxel, or curve clusters, not a rigid triangle surface.': 'This Nanite resource contains skinned, voxel, or curve clusters, not a rigid triangle surface.',
    # Program.cs
    "This SkeletalMesh's own ReferenceSkeleton is not populated (its bind pose data may live outside ": "This SkeletalMesh's own ReferenceSkeleton is not populated (its bind pose data may live outside ",
    # GenericProfileTest.cs
    "This can also mean the folder has no skeletal meshes, the game version is wrong, or the game's mesh format is unsupported.": "This can also mean the folder has no skeletal meshes, the game version is wrong, or the game's mesh format is unsupported.",
    # GenericProfileTest.cs
    'This mesh did not require mappings; .usmap compatibility is still unverified.': 'This mesh did not require mappings; .usmap compatibility is still unverified.',
    # RebirthCollisionGeometry.cs
    'Triangle index exceeds the vertex count.': 'Triangle index exceeds the vertex count.',
    # RebirthCollisionGeometry.cs
    'Truncated cooked collision data.': 'Truncated cooked collision data.',
    # Program.cs
    'Unknown Nanite mode; use AUTO, NATIVE, or FALLBACK.': 'Unknown Nanite mode; use AUTO, NATIVE, or FALLBACK.',
    # RebirthCollisionGeometry.cs
    'Unknown convex-mesh version.': 'Unknown convex-mesh version.',
    # RebirthCollisionGeometry.cs
    'Unknown heightfield version.': 'Unknown heightfield version.',
    # TextureBrowser.cs
    'Unknown texture browser request.': 'Unknown texture browser request.',
    # RebirthCollisionGeometry.cs
    'Unknown triangle-mesh version or midphase.': 'Unknown triangle-mesh version or midphase.',
    # LandscapeExporter.cs
    'Unsupported Landscape subsection topology.': 'Unsupported Landscape subsection topology.',
    # RebirthCollisionGeometry.cs
    'Unsupported convex hull layout.': 'Unsupported convex hull layout.',
    # Program.cs
    'Unsupported flattened StaticMesh buffer-table header.': 'Unsupported flattened StaticMesh buffer-table header.',
    # Program.cs
    'Unsupported flattened StaticMesh meshlet metadata ': 'Unsupported flattened StaticMesh meshlet metadata ',
    # Program.cs
    'Unsupported flattened StaticMesh vertex-buffer metadata ': 'Unsupported flattened StaticMesh vertex-buffer metadata ',
    # RebirthCollisionGeometry.cs
    'Unsupported heightfield sample layout.': 'Unsupported heightfield sample layout.',
    # Program.cs
    'Unsupported inline Rebirth SkeletalMesh vertex metadata ': 'Unsupported inline Rebirth SkeletalMesh vertex metadata ',
    # Program.cs
    'Unsupported inline StaticMesh vertex metadata ': 'Unsupported inline StaticMesh vertex metadata ',
    # Program.cs
    'Unsupported or malformed inline HDR Texture3D LUT.': 'Unsupported or malformed inline HDR Texture3D LUT.',
    # RebirthCollisionGeometry.cs
    'Unsupported triangle index flags.': 'Unsupported triangle index flags.',
    # GenericProfileTest.cs
    'Unversioned skeletal mesh properties need a valid .usmap file.': 'Unversioned skeletal mesh properties need a valid .usmap file.',
    # Program.cs
    'Virtual asset path was not found.': 'Virtual asset path was not found.',
    # GenericTextureExporter.cs
    'Virtual texture decoder returned incompatible image dimensions.': 'Virtual texture decoder returned incompatible image dimensions.',
    # GenericTextureExporter.cs
    'Virtual textures with multiple image layers need an explicit layer selection.': 'Virtual textures with multiple image layers need an explicit layer selection.',
    # Program.cs
    'mapping_type requires a typeName.': 'mapping_type requires a typeName.',
    # Program.cs
    'usmap file was not found.': 'usmap file was not found.',
}

# Messages with varying asset names, counts, or other details.
BRIDGE_FORMAT_MESSAGES = {
    # Multiline bridge errors and texture availability messages.
    'ACL clip uses algorithm {value1} version {value2}; only uniformly sampled ACL versions 3 and {value3} are supported.': 'ACL clip uses algorithm {value1} version {value2}; only uniformly sampled ACL versions 3 and {value3} are supported.',
    "Unknown game profile '{value1}'. Use auto, rebirth, remake, crisis-core, kingdom-hearts-3, or kingdom-hearts-0.2.": "Unknown game profile '{value1}'. Use auto, rebirth, remake, crisis-core, kingdom-hearts-3, or kingdom-hearts-0.2.",
    'Texture has no readable mip (platform data: {value1}, mips: {value2}, format: {value3}, platform size: {value4}x{value5}, imported size: {value6}x{value7}, expected bulk: {value8}, bulk exists: {value9}, related files: {value10}, mip headers: {value11}).': 'Texture has no readable mip (platform data: {value1}, mips: {value2}, format: {value3}, platform size: {value4}x{value5}, imported size: {value6}x{value7}, expected bulk: {value8}, bulk exists: {value9}, related files: {value10}, mip headers: {value11}).',
    'Unsupported inline StaticMesh position metadata ({value1}/{value2} vertices, stride={value3}, item={value4}).': 'Unsupported inline StaticMesh position metadata ({value1}/{value2} vertices, stride={value3}, item={value4}).',
    'Unsupported inline StaticMesh index metadata ({value1} bytes, item={value2}, index32={value3}).': 'Unsupported inline StaticMesh index metadata ({value1} bytes, item={value2}, index32={value3}).',
    'Animation has {value1} track(s) in TrackToSkeletonMapTable but its ACL clip holds {value2}; the clip does not belong to this AnimSequence.': 'Animation has {value1} track(s) in TrackToSkeletonMapTable but its ACL clip holds {value2}; the clip does not belong to this AnimSequence.',
    'Destruction streams disagree: expected {value1}; got {value2}.': 'Destruction streams disagree: expected {value1}; got {value2}.',
    '{value1} is generated by the running game and has no stored image pixels to import.': '{value1} is generated by the running game and has no stored image pixels to import.',
    # AclDecompressor.cs
    'ACL clip has invalid bit rate {value1}.': 'ACL clip has invalid bit rate {value1}.',
    # AclDecompressor.cs
    'ACL rotation format {value1} is not supported (expected QuatDropW_Variable).': 'ACL rotation format {value1} is not supported (expected QuatDropW_Variable).',
    # AclDecompressor.cs
    'ACL scale format {value1} is not supported (expected Vector3_Variable).': 'ACL scale format {value1} is not supported (expected Vector3_Variable).',
    # AclDecompressor.cs
    'ACL translation format {value1} is not supported (expected Vector3_Variable).': 'ACL translation format {value1} is not supported (expected Vector3_Variable).',
    # Program.cs
    'Actor/template was not found: {value1}': 'Actor/template was not found: {value1}',
    # Program.cs
    'CUE4Parse returned an empty {value1} for {value2}.': 'CUE4Parse returned an empty {value1} for {value2}.',
    # Program.cs
    "Could not locate SkeletalMesh export '{value1}'.": "Could not locate SkeletalMesh export '{value1}'.",
    # Program.cs
    "Could not locate StaticMesh export '{value1}'.": "Could not locate StaticMesh export '{value1}'.",
    # Program.cs
    'DDS block wrapper does not support {value1}.': 'DDS block wrapper does not support {value1}.',
    # Program.cs
    'FF7 meshlet {value1} has an invalid local vertex index.': 'FF7 meshlet {value1} has an invalid local vertex index.',
    # Program.cs
    'FF7 meshlet {value1} references vertex {value2}/{value3}.': 'FF7 meshlet {value1} references vertex {value2}/{value3}.',
    # Program.cs
    'FF7 section {value1} index range is invalid.': 'FF7 section {value1} index range is invalid.',
    # Program.cs
    'Inline Rebirth SkeletalMesh color count {value1} does not match {value2} vertices.': 'Inline Rebirth SkeletalMesh color count {value1} does not match {value2} vertices.',
    # Program.cs
    'Inline Rebirth SkeletalMesh weight count {value1} does not match {value2} vertices.': 'Inline Rebirth SkeletalMesh weight count {value1} does not match {value2} vertices.',
    # Program.cs
    'Inline StaticMesh index ranges are invalid ({value1}/{value2}).': 'Inline StaticMesh index ranges are invalid ({value1}/{value2}).',
    # Program.cs
    'Invalid FF7 meshlet batch {value1}.': 'Invalid FF7 meshlet batch {value1}.',
    # BinaryGeometryExporter.cs
    'Invalid {value1} row.': 'Invalid {value1} row.',
    # Program.cs
    'Legacy StaticMesh index {value1} references vertex {value2}/{value3}.': 'Legacy StaticMesh index {value1} references vertex {value2}/{value3}.',
    # Program.cs
    'Legacy index count {value1} is smaller than the section ranges ({value2}).': 'Legacy index count {value1} is smaller than the section ranges ({value2}).',
    # BinaryGeometryExporter.cs
    'Mismatched {value1} triangle count.': 'Mismatched {value1} triangle count.',
    # BinaryGeometryExporter.cs
    'Mismatched {value1} vertex count.': 'Mismatched {value1} vertex count.',
    # BinaryGeometryExporter.cs
    'Missing {value1} stream.': 'Missing {value1} stream.',
    # NaniteMeshExporter.cs
    'Nanite cluster count mismatch: decoded {value1}, expected {value2}.': 'Nanite cluster count mismatch: decoded {value1}, expected {value2}.',
    # NaniteMeshExporter.cs
    'Nanite dependency page {value1} has no decoded vertex references.': 'Nanite dependency page {value1} has no decoded vertex references.',
    # NaniteMeshExporter.cs
    "Nanite material index {value1} exceeds the mesh's {value2} material slots.": "Nanite material index {value1} exceeds the mesh's {value2} material slots.",
    # NaniteMeshExporter.cs
    'Nanite page {value1} could not be decoded; incomplete native geometry was rejected.': 'Nanite page {value1} could not be decoded; incomplete native geometry was rejected.',
    # NaniteMeshExporter.cs
    'Nanite vertex has a non-finite {value1}.': 'Nanite vertex has a non-finite {value1}.',
    # NaniteMeshExporter.cs
    'Native Nanite geometry exceeds the {value1}-triangle limit; no truncated mesh was imported.': 'Native Nanite geometry exceeds the {value1}-triangle limit; no truncated mesh was imported.',
    # GenericProfileTest.cs
    'No readable skeletal mesh found after checking {value1} packages ({value2} read failures).': 'No readable skeletal mesh found after checking {value1} packages ({value2} read failures).',
    # Program.cs
    "No serialized export-bundle entry was found for '{value1}'.": "No serialized export-bundle entry was found for '{value1}'.",
    # Program.cs
    'Remake animation maps {value1} track(s), but its ACL clip holds {value2}.': 'Remake animation maps {value1} track(s), but its ACL clip holds {value2}.',
    # Program.cs
    'SkeletalMesh section {value1} vertex range is invalid.': 'SkeletalMesh section {value1} vertex range is invalid.',
    # Program.cs
    'SkeletalMesh vertex {value1} has an invalid section-local bone index.': 'SkeletalMesh vertex {value1} has an invalid section-local bone index.',
    # Program.cs
    'SkeletalMesh vertex {value1} references an invalid skeleton bone.': 'SkeletalMesh vertex {value1} references an invalid skeleton bone.',
    # Program.cs
    "StaticMesh bulk payload '{value1}' is unavailable.": "StaticMesh bulk payload '{value1}' is unavailable.",
    # Program.cs
    'StaticMesh position/attribute count mismatch ({value1} vs {value2}).': 'StaticMesh position/attribute count mismatch ({value1} vs {value2}).',
    # Program.cs
    'StaticMesh position/color count mismatch ({value1} vs {value2}).': 'StaticMesh position/color count mismatch ({value1} vs {value2}).',
    # GenericTextureExporter.cs
    'Texture decoder returned an empty {value1} image.': 'Texture decoder returned an empty {value1} image.',
    # GenericUnreal.cs
    "The package contains no {value1} export at '{value2}'.": "The package contains no {value1} export at '{value2}'.",
    # GenericUnreal.cs
    'The package contains no {value1} export.': 'The package contains no {value1} export.',
    # Program.cs
    'Unexpected FF7 LOD-info count {value1}.': 'Unexpected FF7 LOD-info count {value1}.',
    # Program.cs
    'Unexpected Rebirth static-mesh LOD count {value1}.': 'Unexpected Rebirth static-mesh LOD count {value1}.',
    # Program.cs
    'Unexpected secondary FF7 LOD-info count {value1}.': 'Unexpected secondary FF7 LOD-info count {value1}.',
    # GenericUnreal.cs
    "Unknown CUE4Parse UE4/UE5 profile '{value1}'.": "Unknown CUE4Parse UE4/UE5 profile '{value1}'.",
    # Program.cs
    'Unsupported Rebirth LOD flags (cookedOut={value1}, inlined={value2}).': 'Unsupported Rebirth LOD flags (cookedOut={value1}, inlined={value2}).',
    # Program.cs
    'Unsupported inline Rebirth SkeletalMesh UV metadata ({value1}x{value2}).': 'Unsupported inline Rebirth SkeletalMesh UV metadata ({value1}x{value2}).',
    # Program.cs
    'Unsupported inline StaticMesh UV metadata ({value1}x{value2}).': 'Unsupported inline StaticMesh UV metadata ({value1}x{value2}).',
    # Program.cs
    'Unsupported inline StaticMesh color metadata ({value1}/{value2}x{value3}).': 'Unsupported inline StaticMesh color metadata ({value1}/{value2}x{value3}).',
    # GenericTextureExporter.cs
    '{value1} has no readable {value2} image.': '{value1} has no readable {value2} image.',
}

# Prefixes followed by an external error or a path.
BRIDGE_PREFIX_MESSAGES = {
    'Compression library could not be loaded: ': 'Compression library could not be loaded: {detail}',
    'Mappings (.usmap) file could not be read or seems invalid: ': 'Mappings (.usmap) file could not be read or seems invalid: {detail}',
    'Readable skeletal mesh found: ': 'Readable skeletal mesh found: {detail}',
    'First read failure: ': 'First read failure: {detail}',
    'Profile test could not finish: ': 'Profile test could not finish: {detail}',
}


def _compile_pattern(template):
    parts = []
    for literal, field, _spec, _conversion in _string.Formatter().parse(template):
        parts.append(_re.escape(literal))
        if field:
            parts.append("(?P<" + field + ">.*?)")
    return _re.compile("".join(parts), _re.DOTALL)

# Prefer templates with more fixed text over generic ones.
_FORMATS = sorted(((template, _compile_pattern(template)) for template in BRIDGE_FORMAT_MESSAGES),
                  key=lambda item: -len(_re.sub(r"\{[^}]+\}", "", item[0])))


def localize_bridge_message(message):
    """Translate known bridge messages, preserving unknown external details."""
    if not isinstance(message, str):
        return message
    if message in BRIDGE_EXACT_MESSAGES:
        return BRIDGE_EXACT_MESSAGES[message]
    for template, pattern in _FORMATS:
        match = pattern.fullmatch(message)
        if match:
            return BRIDGE_FORMAT_MESSAGES[template].format(**match.groupdict())
    for prefix, translation in BRIDGE_PREFIX_MESSAGES.items():
        if message.startswith(prefix):
            detail = localize_bridge_message(message[len(prefix):])
            return translation.format(detail=detail)
    return message
