# Generic animation montages and composites

The generic animation browser includes compatible `AnimSequence`, `AnimMontage`
and `AnimComposite` assets, matched to the selected armature's source Skeleton.
An explicit animation package path works too. Sequence imports create Actions;
montages and composites create editable NLA strips that reference source Actions.

The assembly importer preserves segment timeline offsets, source trims, signed
effective play rates and loop counts. Sequence `RateScale` is normalized out of
the source Action's timing before applying the segment's effective rate. This
avoids playing a rate-scaled source twice as fast. Negative segment rates play
the trimmed range backwards, starting at its authored end. These semantics were
checked against the locally available UE4.27 `FAnimSegment::GetAnimationData`.

Each segment has its own NLA track, with extrapolation set to Nothing. Existing
NLA tracks remain intact. The Montage Slot field chooses which authored slot
plays initially; blank selects the first slot. Other slots are imported as muted
tracks because reproducing gameplay slot blends requires the animation graph.
An invalid explicit slot name stops import and lists the available slots.

The Set as Active Action option clears the active Action for an assembly so NLA
can play. Turning it off retains the current Action and reports that it may
override NLA. Source clips use the normal generic Skeleton compatibility guard
and can bake supported additive clips onto their reference poses.

Montage sections become timeline markers. Their authored names, next-section
links, selected slot and created track names are retained in the armature's
`ue_animation_assemblies` JSON property. Playback follows the authored linear
layout once: next-section jumps and cycles are not executed. This makes cyclic
montages finite and editable rather than guessing gameplay playback state.

Currently only readable `AnimSequence` segment references are imported. Nested
composite/montage segment references are reported as unsupported. Source segment
errors remain in metadata and the import log; an assembly with no usable segments
fails. Notifies, animation Blueprints, runtime slot/layer masks, root-motion
extraction, morph/material curves and montage blend profiles are not evaluated.
The existing root bone animation remains part of the imported sequence Action.

Assembly construction rolls back created Actions, NLA tracks, timeline markers,
metadata and active Action on failure. Existing tracks and Actions are preserved.

## Validation

Run Blender in background mode with an isolated `BLENDER_USER_CONFIG` and
`--python-exit-code 1 --python bridge/blender_animation_assembly_test.py`.
Fixtures evaluate actual bone poses for trimmed, rate-scaled, looping and reverse
segments, slot selection, composite offsets and a failed Skeleton reference.
They also verify one source Action is shared by repeated segments within an
assembly, section cycles remain metadata, and failure rollback is complete.

The separate `bridge/blender_animation_assembly_game_test.py` accepts an ignored
private configuration file and discovers an exact-class asset, builds its source
Skeleton rig, imports the assembly, evaluates poses and checks compatible-asset
indexing. It was exercised on a Security Breach montage and a Hi-Fi Rush composite.
