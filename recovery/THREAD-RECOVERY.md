# Bounded measured bolt recovery

This path is opt-in through the typed `SmoothIntent` request. It supports one
measured single-start thread, an axial cylindrical/chamfered head, a blind lobed
recess and a measured thread-end transition. Other geometry is explicitly
unsupported. It does not identify a thread standard or claim recovery of the
original CAD history.

The source remains immutable. `ThreadPlan` and `BoltPlan` record the measured
coordinate frame, phase, axial intervals, source hash, inferred profile and user
targets. User-confirmed pitch, head diameter and overall length are separate from
measured/inferred root, crest, taper, recess and runout dimensions. Contradictory
targets are rejected before construction.

The implementation uses the existing OCP kernel and SciPy/NumPy/Trimesh tools.
The ruled helical-face construction adapts the Apache-2.0 cq_warehouse algorithm;
copyright, modification notice and license accompany `thread_kernel.py`. No
CadQuery runtime or hosted service was added. The recess is an extrusion of its
measured polygon, intersected with the measured blind-bottom cone. Its many
section segments are exposed rather than represented as invented smooth arcs.
The runout is a ruled loft of measured radial sections, sewn to exact native
boundary wires. Final pcurves are recomputed with OCCT SameParameter.

Acceptance under `smooth_user_intent` requires a complete manifold solid, an
adaptive audit of every native edge/pcurve within an internal 0.000001 mm
serialization consistency bound, unchanged source topology/hash, independently
measured dimensions, pitch/handedness, root/crest and periodic-profile agreement,
and blind/lobed-recess material witnesses. The literal sampled mesh-fidelity
flag is preserved separately and can remain false. Full source vertex and
bidirectional surface deviations are reported, including the localized runout
approximation. The internal vertex diagnostic budget is not a user-confirmed
manufacturing tolerance.

The final export uses OCCT's exact rational NURBS representation conversion.
Rhino 5 independently accepted the resulting research candidate as one valid
closed polysurface with no naked/nonmanifold edges. The raw exported OCCT exact
parameter-correspondence flag remains false: converted rational parameterizations
are not interchangeable with the original analytic parameterizations. This is
reported as a warning, not rewritten as a passing flag. Native pre-conversion
correspondence and final geometry/material checks remain separate facts. Kernel
checks alone do not establish interoperability with another CAD system.

Parametric tests check known thread pitch/handedness under rigid placement,
independent radial-profile material and analytic volume, rejection of rings and
nonperiodic data, invalid typed operations, and unsupported nonthread input
without output or source modification. API and worker tests cover typed intent
transport and accepted-only exports.
