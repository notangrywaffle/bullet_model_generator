"""UV unwrapping, and the head island in particular.

The case head carries the headstamp, so it needs the whole texture rather than
the sliver of `v` space a cylindrical unwrap would give it. That means a polar
island and a seam, and the seam is the fiddly part: the head runs into the rim
through a fillet, so those vertices are smooth and would otherwise be shared.
"""

import math

import pytest

from bulletgen.assembly import build_case, build_projectile
from bulletgen.materials import CASE_BODY, CASE_HEAD
from bulletgen.specs.loader import load_cartridges, load_primers, load_projectile_types

from .loads import METALLIC, representative

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
TYPES = load_projectile_types()
SLUGS = sorted(CARTRIDGES)


def _case(slug, lod=0):
    spec = CARTRIDGES[slug]
    return build_case(spec, PRIMERS.get(spec.primer), lod).meshes[0]


def _uvs_for(mesh, material):
    indices = sorted({i for f in mesh.faces if f.material == material for i in f.indices})
    assert indices, f"no faces tagged {material}"
    return [mesh.uvs[i] for i in indices]


@pytest.mark.parametrize("slug", SLUGS)
def test_case_head_is_its_own_material(slug):
    # The designer finds the surface to stamp by this name, and the MTL wires
    # the height map onto it.
    mesh = _case(slug)
    assert CASE_HEAD in mesh.materials
    assert CASE_BODY in mesh.materials


@pytest.mark.parametrize("slug", SLUGS)
@pytest.mark.parametrize("lod", [0, 1])
def test_head_uvs_fill_the_texture_square(slug, lod):
    uvs = _uvs_for(_case(slug, lod), CASE_HEAD)
    us = [u for u, _ in uvs]
    vs = [v for _, v in uvs]

    assert 0.0 <= min(us) and max(us) <= 1.0
    assert 0.0 <= min(vs) and max(vs) <= 1.0
    # The disc should be inscribed in the square, not crammed into a corner.
    assert max(us) - min(us) > 0.9
    assert max(vs) - min(vs) > 0.9


@pytest.mark.parametrize("slug", SLUGS)
def test_head_unwrap_is_polar_and_centred(slug):
    # Every head vertex should sit at a UV radius proportional to its distance
    # from the axis, centred on (0.5, 0.5).
    spec = CARTRIDGES[slug]
    mesh = _case(slug)
    rim_r = spec.value("rim_diameter") / 2.0

    for face in mesh.faces:
        if face.material != CASE_HEAD:
            continue
        for i in face.indices:
            x, y, _ = mesh.vertices[i]
            u, v = mesh.uvs[i]
            model_r = math.hypot(x, y)
            uv_r = math.hypot(u - 0.5, v - 0.5)
            assert uv_r == pytest.approx(0.5 * model_r / rim_r, abs=0.01)


def _signed_area(a, b, c):
    return 0.5 * ((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))


@pytest.mark.parametrize("slug", SLUGS)
@pytest.mark.parametrize("lod", [0, 1])
def test_head_texture_is_not_mirrored(slug, lod):
    """The headstamp must read the right way round when you look at the head.

    A texture is read from outside the surface. The case head faces -Z, so it is
    viewed from -Z, where model +X appears to the *left* -- mapping U along +X
    there produces a mirrored stamp, which is exactly what happened first time.

    Checked as handedness rather than by reading pixels: for each head triangle,
    project it onto its own plane in a basis that is right-handed with respect
    to its outward normal, and require the UV winding to have the same sign. If
    the two disagree the map is flipped.
    """
    mesh = _case(slug, lod)
    checked = 0

    for face in mesh.faces:
        if face.material != CASE_HEAD:
            continue
        for i in range(1, len(face.indices) - 1):
            tri = (face.indices[0], face.indices[i], face.indices[i + 1])
            p = [mesh.vertices[j] for j in tri]
            uv = [mesh.uvs[j] for j in tri]

            e1 = [p[1][k] - p[0][k] for k in range(3)]
            e2 = [p[2][k] - p[0][k] for k in range(3)]
            # Winding is outward, so this is the outward normal.
            n = (
                e1[1] * e2[2] - e1[2] * e2[1],
                e1[2] * e2[0] - e1[0] * e2[2],
                e1[0] * e2[1] - e1[1] * e2[0],
            )
            n_len = math.sqrt(sum(c * c for c in n))
            if n_len < 1e-12:
                continue

            t_len = math.sqrt(sum(c * c for c in e1))
            t = [c / t_len for c in e1]
            nn = [c / n_len for c in n]
            # b = n x t completes a right-handed frame with t x b = n.
            b = (
                nn[1] * t[2] - nn[2] * t[1],
                nn[2] * t[0] - nn[0] * t[2],
                nn[0] * t[1] - nn[1] * t[0],
            )

            def project(point):
                d = [point[k] - p[0][k] for k in range(3)]
                return (
                    sum(d[k] * t[k] for k in range(3)),
                    sum(d[k] * b[k] for k in range(3)),
                )

            surface_area = _signed_area(*[project(q) for q in p])
            uv_area = _signed_area(*uv)
            if abs(uv_area) < 1e-12 or abs(surface_area) < 1e-12:
                continue

            assert (uv_area > 0) == (surface_area > 0), (
                f"{slug} lod{lod}: head UVs are mirrored -- the headstamp would "
                f"read backwards on the model"
            )
            checked += 1

    assert checked > 0, "no head triangles were checked"


@pytest.mark.parametrize("slug", SLUGS)
def test_body_keeps_its_cylindrical_unwrap(slug):
    # u wraps the circumference exactly once and v runs the profile.
    uvs = _uvs_for(_case(slug), CASE_BODY)
    us = [u for u, _ in uvs]
    assert min(us) == pytest.approx(0.0, abs=1e-9)
    assert max(us) == pytest.approx(1.0, abs=1e-9)


@pytest.mark.parametrize("slug", SLUGS)
def test_uv_seam_splits_vertices_without_creasing_shading(slug):
    """The seam must be a texture boundary only.

    Splitting normals there too would put a visible hard edge around the case
    head where the fillet is supposed to blend smoothly into the rim.
    """
    mesh = _case(slug)
    by_position = {}
    for i, (x, y, z) in enumerate(mesh.vertices):
        key = (round(x, 5), round(y, 5), round(z, 5))
        by_position.setdefault(key, []).append(i)

    seams = 0
    for indices in by_position.values():
        if len(indices) < 2:
            continue
        uv_sets = {mesh.uvs[i] for i in indices}
        normal_sets = {tuple(round(c, 5) for c in mesh.normals[i]) for i in indices}
        if len(uv_sets) > 1 and len(normal_sets) == 1:
            seams += 1

    assert seams > 0, "found no UV-only seam; the head island cannot exist without one"


@pytest.mark.parametrize("slug", METALLIC)
def test_projectiles_have_no_cap_island(slug):
    # Only the case head needs one. A projectile is unwrapped end to end.
    mesh = build_projectile(CARTRIDGES[slug], TYPES[representative(slug)], 0).meshes[0]
    us = [u for u, _ in mesh.uvs]
    assert min(us) == pytest.approx(0.0, abs=1e-9)
    assert max(us) == pytest.approx(1.0, abs=1e-9)
