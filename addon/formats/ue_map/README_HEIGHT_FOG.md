# Stock Unreal exponential height fog

The package UMAP **Height Fog** option imports standard
`ExponentialHeightFogComponent` entries as editable finite volume approximations.
It is independent of model and ordinary light import. The source component
transform/visibility and fog settings remain available on the component Empty;
its child volume evaluates height-dependent density in world coordinates.

The density/falloff conversion follows the locally available UE4.27 SceneCore
and height-fog shader equations, including a second exponential layer and import
scale. Component properties drive the density, falloff, height offsets and finite
extents. A camera-distance exclusion approximates StartDistance. Rebirth's
existing ContextA-specific fog path remains separate and is not duplicated.

This is a finite approximation, not Unreal's entire atmospheric renderer.
Directional/cubemap inscattering, the pathwise FogMaxOpacity cap and receiver
FogCutoffDistance are retained as metadata rather than fully reproduced.
Overlapping fog volumes add extinction; Unreal's active-fog selection is not
emulated. Inspect the stored limitations property and adjust volume extents for
the shot. Tests compare evaluated density nodes with the source equations and
check scale, height, visibility and option behavior.
