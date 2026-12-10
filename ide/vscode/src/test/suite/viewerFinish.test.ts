//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// How a face whose CMF set says how it is lit beyond its colour - how rough, how
// metallic, how strong its specular, its index, what it lets through and gives
// off - gets drawn in the 3D view: 'finish.ts', which mirrors 'finished_light' in
// 'src/partcad/builtin/render/raster_scene.py'.
//
// What can be held here without a GPU is held: the Phong parameters a finish
// becomes, that a primitive's glTF material brings its finish and keeps it apart
// from one with none, and that the shader patch still finds the places in
// three's Phong shader it goes - so that a three upgrade that moves them fails
// here rather than drawing a finish without its reflection, silently. The
// constants' agreement with the Python side is held by a test there, which reads
// 'finish.ts' itself.
//

import * as assert from 'assert';
import * as THREE from 'three';

import {
    Appearance,
    DEFAULT_APPEARANCE,
    appearanceKey,
    ownAppearance,
    primitiveAppearance,
} from '../../webview/appearance';
import {
    ADDITION_ANCHOR,
    DECLARATION_ANCHOR,
    DEFAULT_IOR,
    DEFAULT_SPECULAR,
    DIELECTRIC_F0,
    FINISH_EXTRAS,
    Finish,
    MAX_SHININESS,
    METAL_ROUGHNESS_DEFINE,
    PLAIN_SHININESS,
    PLAIN_SPECULAR,
    TINT_ANCHOR,
    applyFinish,
    blinnPhong,
    dielectricF0,
    f0Of,
    finishStateOf,
    finishedPhong,
    parseFinish,
    prepareFinish,
    roomFresnel,
    setFinishShown,
    shininessOf,
    shownFinish,
    transmissionBlend,
    withRoomReflection,
} from '../../webview/finish';

/** A finish of 'roughness' and 'metallic', the rest as a finish that says no more is read ('parseFinish'). */
function finishOf(roughness: number, metallic: number, more: Partial<Finish> = {}): Finish {
    return { roughness, metallic, specular: DEFAULT_SPECULAR, ior: DEFAULT_IOR, transmission: 0, ...more };
}

function close(actual: number, expected: number, what: string, tolerance = 1e-6): void {
    assert.ok(Math.abs(actual - expected) <= tolerance, `${what}: ${actual} is not ${expected}`);
}

suite('How a finish is drawn', () => {
    test("the default roughness is three's own Phong shininess, and rougher is duller", () => {
        // 'raster_scene.shininess_of': 2 / r^4 - 2, 30 at 0.5.
        close(shininessOf(0.5), 30, 'shininess at 0.5');
        close(shininessOf(0.25), 2 / 0.25 ** 4 - 2, 'shininess at 0.25');
        assert.ok(shininessOf(0.2) > shininessOf(0.5) && shininessOf(0.5) > shininessOf(0.8));
        // Clamped as the shaded render clamps it: a mirror is not infinitely sharp,
        // and the roughest finish still has a highlight.
        assert.strictEqual(shininessOf(0), MAX_SHININESS);
        assert.strictEqual(shininessOf(1), 1);
    });

    test('a finish of the default roughness and no metal is lit as any other face, but for its specular', () => {
        const phong = finishedPhong(0xdaa520, finishOf(0.5, 0));
        const goldenrod = new THREE.Color(0xdaa520);
        assert.ok(phong.color.equals(goldenrod));
        close(phong.shininess, 30, 'shininess');
        // A dielectric's 0.04, where three's default is #111111.
        for (const channel of [phong.specular.r, phong.specular.g, phong.specular.b]) {
            close(channel, DIELECTRIC_F0, 'specular');
        }
    });

    test('metal has no diffuse colour and its specular is its colour', () => {
        const phong = finishedPhong(0xb87333, finishOf(0.3, 1));
        const copper = new THREE.Color(0xb87333);
        assert.deepStrictEqual([phong.color.r, phong.color.g, phong.color.b], [0, 0, 0]);
        close(phong.specular.r, copper.r, 'red');
        close(phong.specular.g, copper.g, 'green');
        close(phong.specular.b, copper.b, 'blue');

        // Half metal is half of each, in linear light.
        const half = finishedPhong(0xb87333, finishOf(0.3, 0.5));
        close(half.color.r, copper.r / 2, 'diffuse red');
        close(half.specular.g, DIELECTRIC_F0 / 2 + copper.g / 2, 'specular green');
    });

    test('a finish is two numbers from 0 to 1, and nothing else is one', () => {
        assert.deepStrictEqual(parseFinish({ roughness: 0.25, metallic: 1 }), finishOf(0.25, 1));
        assert.deepStrictEqual(parseFinish({ roughness: -1, metallic: 3 }), finishOf(0, 1));
        for (const junk of [undefined, null, 'shiny', 0.5, {}, { roughness: 0.5 }, { roughness: '0.5', metallic: 0 }]) {
            assert.strictEqual(parseFinish(junk), undefined, JSON.stringify(junk));
        }
        assert.strictEqual(parseFinish({ roughness: NaN, metallic: 0 }), undefined);
    });

    test('a primitive brings its finish with its colour, and is a look of its own', () => {
        // What 'wrapper_gltf._with_looks' writes for brushed red steel.
        const material = new THREE.MeshStandardMaterial({ color: 0xff0000 });
        material.userData.partcadColor = '#FF0000';
        material.userData[FINISH_EXTRAS] = { roughness: 0.25, metallic: 1 };

        const own = ownAppearance(material, true);
        const finish = finishOf(0.25, 1);
        assert.deepStrictEqual(own, { color: 0xff0000, opacity: 1, finish });
        const drawn = primitiveAppearance(own, DEFAULT_APPEARANCE);
        assert.deepStrictEqual(drawn, { color: 0xff0000, opacity: 1, finish });
        // Red polished and red with no finish are two materials.
        assert.notStrictEqual(appearanceKey(drawn), appearanceKey({ color: 0xff0000, opacity: 1 }));
        assert.notStrictEqual(
            appearanceKey(drawn),
            appearanceKey({ color: 0xff0000, opacity: 1, finish: finishOf(0.8, 1) }),
        );
        // And a one-sided wall of it is still one-sided.
        assert.deepStrictEqual(primitiveAppearance(own, { ...DEFAULT_APPEARANCE, oneSided: true }), {
            ...drawn,
            oneSided: true,
        });
        material.dispose();
    });

    test("a primitive with a finish and no colour of its own is in its node's colour", () => {
        // A set saying a finish and no colour: 'partcadColor' is null, and the base
        // colour is only the file's stand-in for a reader that knows no extras.
        const material = new THREE.MeshStandardMaterial({ color: 0xdaa520 });
        material.userData.partcadColor = null;
        material.userData[FINISH_EXTRAS] = { roughness: 0.8, metallic: 0 };

        const own = ownAppearance(material, true);
        assert.deepStrictEqual(own, { finish: finishOf(0.8, 0) });
        const node: Appearance = { color: 0x336699, opacity: 0.5, oneSided: true };
        assert.deepStrictEqual(primitiveAppearance(own, node), { ...node, finish: finishOf(0.8, 0) });
        material.dispose();
    });

    test('a primitive that says no finish is drawn as it always was', () => {
        const material = new THREE.MeshStandardMaterial({ color: 0xc91a09 });
        assert.deepStrictEqual(ownAppearance(material, true), { color: 0xc91a09, opacity: 1 });
        assert.strictEqual(appearanceKey({ color: 0xc91a09, opacity: 1 }), 'c91a09ff');
        material.dispose();
    });

    test("the room reflection still finds where it goes in three's Phong shader", () => {
        const phong = THREE.ShaderLib.phong.fragmentShader;
        const patched = withRoomReflection(phong);
        assert.ok(patched !== undefined, "three's Phong shader has moved the places the reflection goes");
        // Declared after three's light functions, the image's tint after the
        // Phong material sets its specular colour and before any light reads it,
        // and the reflection added once every light of three's has been.
        assert.ok(patched.indexOf(DECLARATION_ANCHOR) < patched.indexOf('vec3 partcadRoomReflection('));
        assert.ok(
            patched.indexOf(TINT_ANCHOR) < patched.indexOf('partcadMapMetal * partcadMapTint * ( sampledDiffuseColor'),
        );
        assert.ok(
            patched.indexOf('partcadMapMetal * partcadMapTint * ( sampledDiffuseColor') <
                patched.indexOf('lights_fragment_begin'),
        );
        assert.ok(patched.indexOf(ADDITION_ANCHOR) < patched.indexOf('+= partcadRoomReflection('));
        assert.strictEqual(withRoomReflection('void main() {}'), undefined);

        // What the patch reads of three's: the lights' functions, and what its
        // light loop leaves in scope. Renamed in three, and this patch would not
        // compile, which only a GPU would say.
        const chunks = THREE.ShaderChunk as unknown as Record<string, string>;
        for (const name of [
            'getAmbientLightIrradiance',
            'getLightProbeIrradiance',
            'getHemisphereLightIrradiance',
            'getPointLightInfo',
            'getSpotLightInfo',
        ]) {
            assert.ok(chunks.lights_pars_begin.includes(name), name);
        }
        for (const name of ['geometryPosition', 'geometryNormal', 'geometryViewDir']) {
            assert.ok(chunks.lights_fragment_begin.includes(`vec3 ${name} =`), name);
        }
        assert.ok(chunks.lights_phong_fragment.includes('material.specularColor'));
        // The specular strength is three's, read from a map, and set again after it.
        assert.ok(chunks.lights_phong_fragment.includes('material.specularStrength = specularStrength;'));
        assert.ok(chunks.lights_phong_pars_fragment.includes('* material.specularStrength;'));
        assert.ok(
            patched.indexOf(TINT_ANCHOR) < patched.indexOf('material.specularStrength *= partcadSpecularStrength'),
        );
        assert.ok(
            patched.indexOf('material.specularStrength *= partcadSpecularStrength') <
                patched.indexOf('lights_fragment_begin'),
        );
        assert.ok(chunks.map_fragment.includes('vec4 sampledDiffuseColor ='));
    });

    test("a finished material is the viewer's Phong material, set as the finish says", () => {
        const material = new THREE.MeshPhongMaterial();
        const finish = finishOf(0.25, 1);
        applyFinish(material, 0xff0000, finish);

        assert.ok(material.color.equals(new THREE.Color(0, 0, 0)));
        assert.ok(material.specular.equals(new THREE.Color(0xff0000)));
        close(material.shininess, shininessOf(0.25), 'shininess');
        assert.deepStrictEqual(material.userData.finish, finish);

        // Its shader gets the reflection, with its roughness as a uniform, and
        // every finished material shares one program whatever its finish.
        const shader = {
            fragmentShader: THREE.ShaderLib.phong.fragmentShader,
            uniforms: {} as Record<string, THREE.IUniform>,
        };
        material.onBeforeCompile(shader as unknown as THREE.WebGLProgramParametersWithUniforms, undefined as never);
        assert.ok(shader.fragmentShader.includes('partcadRoomReflection('));
        assert.strictEqual(shader.uniforms.partcadRoughness.value, 0.25);
        assert.strictEqual(shader.uniforms.partcadRoomStrength.value, 1);
        assert.strictEqual(shader.uniforms.partcadMapMetal.value, 1);
        assert.strictEqual(shader.uniforms.partcadSpecularStrength.value, 1);
        const other = new THREE.MeshPhongMaterial();
        applyFinish(other, 0x00ff00, finishOf(0.9, 0));
        assert.strictEqual(material.customProgramCacheKey(), other.customProgramCacheKey());
        assert.notStrictEqual(material.customProgramCacheKey(), new THREE.MeshPhongMaterial().customProgramCacheKey());
        material.dispose();
        other.dispose();
    });

    test('below 100% opacity a finish is drawn as the plain material of its colour, and is back at 100%', () => {
        const material = new THREE.MeshPhongMaterial();
        const state = applyFinish(material, 0xb87333, finishOf(0.3, 1));
        const shader = {
            fragmentShader: THREE.ShaderLib.phong.fragmentShader,
            uniforms: {} as Record<string, THREE.IUniform>,
        };
        material.onBeforeCompile(shader as unknown as THREE.WebGLProgramParametersWithUniforms, undefined as never);
        const program = material.customProgramCacheKey();

        setFinishShown(material, false);
        // three's Phong defaults, in the colour itself: any other face of it.
        assert.ok(material.color.equals(new THREE.Color(0xb87333)));
        assert.ok(material.specular.equals(new THREE.Color(PLAIN_SPECULAR)));
        assert.strictEqual(material.shininess, PLAIN_SHININESS);
        // The reflection and the image's tint off, in the uniforms the shader
        // already has: the same program, nothing compiled again.
        assert.strictEqual(shader.uniforms.partcadRoomStrength.value, 0);
        assert.strictEqual(shader.uniforms.partcadMapMetal.value, 0);
        assert.strictEqual(material.customProgramCacheKey(), program);
        assert.strictEqual(shownFinish(material), undefined);
        assert.strictEqual(finishStateOf(material), state);

        setFinishShown(material, true);
        assert.ok(material.color.equals(state.finished.color));
        assert.ok(material.specular.equals(state.finished.specular));
        assert.strictEqual(shader.uniforms.partcadRoomStrength.value, 1);
        assert.strictEqual(shownFinish(material), state);
        material.dispose();

        // A material with no finish is left alone.
        const plain = new THREE.MeshPhongMaterial({ color: 0x336699 });
        setFinishShown(plain, false);
        assert.ok(plain.color.equals(new THREE.Color(0x336699)));
        assert.strictEqual(shownFinish(plain), undefined);
        plain.dispose();
    });

    test('a face drawn with an image is white under it, and drawn as its colour where an image cannot be', () => {
        const material = new THREE.MeshPhongMaterial({ map: new THREE.Texture() });
        const state = prepareFinish(material, 0xffffff, finishOf(0.3, 1), 0x781478);
        // On the GPU: no diffuse colour, the specular white - the image tints it.
        assert.ok(material.color.equals(new THREE.Color(0, 0, 0)));
        assert.ok(material.specular.equals(new THREE.Color(1, 1, 1)));
        // The painter, which draws no image: the finish on the flat colour.
        assert.ok(state.flat.specular.equals(new THREE.Color(0x781478)));
        // White multiplies the image by nothing.
        assert.strictEqual(state.mapTint.getHex(), 0xffffff);
        // And with no image, the two are one.
        const bare = new THREE.MeshPhongMaterial();
        assert.strictEqual(prepareFinish(bare, 0x781478, finishOf(0.3, 1)).flat.specular.getHex(), 0x781478);
        material.map?.dispose();
        material.dispose();
        bare.dispose();
    });

    test('a face drawn with an image its file tinted is that colour under it, metal as the image times it', () => {
        // An OBJ's 'Kd' or a glTF's 'baseColorFactor' beside the image: the
        // albedo the image is multiplied by, on the GPU and in its specular.
        const material = new THREE.MeshPhongMaterial({ map: new THREE.Texture() });
        const tint = 0xff8040;
        const state = applyFinish(material, tint, finishOf(0.3, 1), 0x781478);
        assert.ok(material.specular.equals(new THREE.Color(tint)));
        assert.ok(state.mapTint.equals(new THREE.Color(tint)));
        const shader = {
            fragmentShader: THREE.ShaderLib.phong.fragmentShader,
            uniforms: {} as Record<string, THREE.IUniform>,
        };
        material.onBeforeCompile(shader as unknown as THREE.WebGLProgramParametersWithUniforms, undefined as never);
        assert.strictEqual(shader.uniforms.partcadMapTint.value, state.mapTint);
        // So where it is metal its specular colour is (tint + metal x tint x
        // (image - 1)): the image times the tint, as the render draws it.
        // (three's 'Color.sub' stops at 0, so channel by channel.)
        const image = [0.5, 0.25, 1];
        const metal = shader.uniforms.partcadMapMetal.value as number;
        const tinted = state.mapTint.toArray();
        material.specular.toArray().forEach((channel, i) => {
            const drawn = channel + metal * tinted[i] * (image[i] - 1);
            close(drawn, tinted[i] * image[i], `channel ${i}`);
        });
        material.map?.dispose();
        material.dispose();
    });

    test('a finish drawn with a metallic-roughness image works its look out point by point, in the shader', () => {
        // The image is the specular map's: compiled in by a define, read with
        // the finish's own numbers, and after the image's tint, which it replaces.
        const material = new THREE.MeshPhongMaterial({ specularMap: new THREE.Texture() });
        const finish = { ...finishOf(0.4, 0.8), specular: 0.6, ior: 1.6, transmission: 0.2 };
        const state = applyFinish(material, 0xb87333, finish);
        assert.ok(METAL_ROUGHNESS_DEFINE in (material.defines ?? {}));
        const shader = {
            fragmentShader: THREE.ShaderLib.phong.fragmentShader,
            uniforms: {} as Record<string, THREE.IUniform>,
        };
        material.onBeforeCompile(shader as unknown as THREE.WebGLProgramParametersWithUniforms, undefined as never);
        assert.strictEqual(shader.uniforms.partcadMetallic.value, 0.8);
        assert.strictEqual(shader.uniforms.partcadTransmission.value, 0.2);
        assert.strictEqual(shader.uniforms.partcadSpecular.value, 0.6);
        close(shader.uniforms.partcadDielectric.value as number, ((1.6 - 1) / (1.6 + 1)) ** 2 * 0.6, 'dielectric');
        assert.strictEqual(state.metallic, shader.uniforms.partcadMetallic);
        const patched = shader.fragmentShader;
        assert.ok(patched.indexOf('partcadMapTint * ( sampledDiffuseColor') < patched.indexOf('vSpecularMapUv'));
        assert.ok(patched.indexOf('vSpecularMapUv') < patched.indexOf('lights_fragment_begin'));
        // What three makes of a specular map: its red, as the strength, which the patch undoes.
        const chunks = THREE.ShaderChunk as unknown as Record<string, string>;
        assert.ok(chunks.specularmap_fragment.includes('specularStrength = texelSpecular.r'));
        assert.ok(chunks.specularmap_fragment.includes('vSpecularMapUv'));
        material.specularMap?.dispose();
        material.dispose();
        // A face with none compiles none of it.
        const plain = new THREE.MeshPhongMaterial();
        applyFinish(plain, 0xb87333, finish);
        assert.ok(!(METAL_ROUGHNESS_DEFINE in (plain.defines ?? {})));
        plain.dispose();
    });

    test('the room and a highlight are what the shaded render works out', () => {
        // 'raster_scene.finished_light' for f0 (0.5, 0.3, 0.1), roughness 0.3:
        // the room's Fresnel at dot(N, V) 0.4, damped; and one light's
        // Blinn-Phong at dot(N, H) 0.995 and dot(V, H) 0.8.
        const f0 = new THREE.Color(0.5, 0.3, 0.1);
        const room = roomFresnel(f0, 0.4, 0.3, new THREE.Color());
        close(room.r, 0.4382192, 'room red');
        close(room.g, 0.2814384, 'room green');
        close(room.b, 0.1246576, 'room blue');
        const highlight = blinnPhong(f0, shininessOf(0.3), 0.995, 0.8, new THREE.Color());
        close(highlight.r, 1.4417378823335387, 'highlight red', 1e-9);
        close(highlight.g, 0.8670812997238999, 'highlight green', 1e-9);
        close(highlight.b, 0.29242471711426105, 'highlight blue', 1e-9);
    });
    test('the index and the specular strength make what a dielectric reflects', () => {
        close(dielectricF0(DEFAULT_IOR, DEFAULT_SPECULAR), DIELECTRIC_F0, 'at the defaults');
        close(dielectricF0(2.4, 1), (1.4 / 3.4) ** 2, 'diamond');
        close(dielectricF0(1.5, 0), 0, 'no specular');
        // Below 1 is read as 1: nothing reflected.
        close(dielectricF0(0.5, 1), 0, 'below 1');

        // Half the specular strength: half the reflectance, and half of it at a
        // glance - the Phong material's specular colour stays, and its strength halves.
        const half = finishedPhong(0xdaa520, finishOf(0.5, 0, { specular: 0.5 }));
        close(half.specularStrength, 0.5, 'strength');
        close(half.specular.r, DIELECTRIC_F0, 'specular colour');
        close(f0Of(half, new THREE.Color()).g, DIELECTRIC_F0 / 2, 'f0');
        // None at all reflects nothing, and is not a division by nought.
        const none = finishedPhong(0xdaa520, finishOf(0.5, 0, { specular: 0 }));
        assert.strictEqual(none.specularStrength, 0);
        assert.deepStrictEqual([none.specular.r, none.specular.g, none.specular.b], [0, 0, 0]);
        // A metal reflects all of it at a glance, whatever its specular strength says.
        close(finishedPhong(0xb87333, finishOf(0.3, 1, { specular: 0 })).specularStrength, 1, 'metal');
    });

    test('what lets light through has less of its colour, and blends with what is behind it through it', () => {
        const clear = finishedPhong(0xff0000, finishOf(0.5, 0, { transmission: 0.75 }));
        close(clear.color.r, 0.25, 'diffuse red');
        const blend = transmissionBlend(finishOf(0.5, 0, { transmission: 0.75 }), 1, 0xff8000, new THREE.Color());
        assert.ok(blend !== undefined);
        close(blend.r, 0.75, 'red through');
        close(blend.g, 0.75 * (0x80 / 255), 'green through');
        close(blend.b, 0, 'blue through');
        // A see-through colour lets through what it does besides.
        const glassy = transmissionBlend(finishOf(0.5, 0, { transmission: 0.5 }), 0.5, 0xffffff, new THREE.Color());
        close(glassy!.r, 0.5 + 0.5 * 0.5, 'alpha and transmission');
        // Nothing through a metal, or through what says nothing of it.
        assert.strictEqual(
            transmissionBlend(finishOf(0.5, 1, { transmission: 0.75 }), 1, 0xff0000, new THREE.Color()),
            undefined,
        );
        assert.strictEqual(transmissionBlend(finishOf(0.5, 0), 1, 0xff0000, new THREE.Color()), undefined);

        const material = new THREE.MeshPhongMaterial({ color: 0xff8000 });
        applyFinish(material, 0xff8000, finishOf(0.5, 0, { transmission: 0.75 }));
        assert.strictEqual(material.blending, THREE.CustomBlending);
        assert.strictEqual(material.blendSrc, THREE.SrcAlphaFactor);
        assert.strictEqual(material.blendDst, THREE.ConstantColorFactor);
        assert.strictEqual(material.blendDstAlpha, THREE.OneFactor);
        assert.ok(material.transparent);
        close(material.blendColor.g, 0.75 * (0x80 / 255), 'blend colour');
        // Drawn plain under the Opacity slider, and blended as any other face.
        setFinishShown(material, false);
        assert.strictEqual(material.blending, THREE.NormalBlending);
        setFinishShown(material, true);
        assert.strictEqual(material.blending, THREE.CustomBlending);
        material.dispose();
    });

    test('a glowing face gives off its colour, as strong as it says, and none drawn plain', () => {
        const material = new THREE.MeshPhongMaterial();
        applyFinish(material, 0x202020, finishOf(0.5, 0, { emission: { color: 0x30ff40, strength: 2 } }));
        const glow = new THREE.Color().setHex(0x30ff40, THREE.SRGBColorSpace).multiplyScalar(2);
        close(material.emissive.r, glow.r, 'emissive red');
        close(material.emissive.g, glow.g, 'emissive green');
        setFinishShown(material, false);
        assert.ok(material.emissive.equals(new THREE.Color(0, 0, 0)));
        material.dispose();
    });

    test('a finish says the rest of its light where it says it, and the default where it does not', () => {
        assert.deepStrictEqual(
            parseFinish({
                roughness: 0.1,
                metallic: 0,
                specular: 0.5,
                ior: 1.586,
                transmission: 0.6,
                emission: { color: '#30FF40', strength: 2 },
            }),
            finishOf(0.1, 0, {
                specular: 0.5,
                ior: 1.586,
                transmission: 0.6,
                emission: { color: 0x30ff40, strength: 2 },
            }),
        );
        // Junk is the default, and a glow of nothing or of no colour is none.
        assert.deepStrictEqual(
            parseFinish({ roughness: 0.1, metallic: 0, specular: 'x', ior: 0.5, transmission: 9, emission: 'red' }),
            finishOf(0.1, 0, { ior: 1, transmission: 1 }),
        );
        assert.deepStrictEqual(
            parseFinish({ roughness: 0.1, metallic: 0, emission: { color: '#30FF40', strength: 0 } }),
            finishOf(0.1, 0),
        );
    });

    test('a finish of two numbers is keyed as it always was, and the rest of its light makes it another look', () => {
        const red: Appearance = { color: 0xff0000, opacity: 1, finish: finishOf(0.25, 1) };
        assert.strictEqual(appearanceKey(red), 'ff0000ff~r0.250m1.000');
        const keys = new Set(
            [
                finishOf(0.25, 1, { specular: 0.5 }),
                finishOf(0.25, 1, { ior: 1.6 }),
                finishOf(0.25, 1, { transmission: 0.5 }),
                finishOf(0.25, 1, { emission: { color: 0xff0000, strength: 1 } }),
                finishOf(0.25, 1, { emission: { color: 0xff0000, strength: 2 } }),
            ].map((finish) => appearanceKey({ ...red, finish })),
        );
        assert.strictEqual(keys.size, 5);
        assert.ok(!keys.has(appearanceKey(red)));
    });

    test('the room and a highlight of a weaker specular are what the shaded render works out', () => {
        // As above, for f0 (0.05, 0.03, 0.01) and a specular strength of 0.5:
        // towards 0.5 at a glance rather than 1.
        const f0 = new THREE.Color(0.05, 0.03, 0.01);
        const room = roomFresnel(f0, 0.4, 0.3, new THREE.Color(), 0.5);
        close(room.r, 0.0623288, 'room red');
        close(room.g, 0.04665072, 'room green');
        close(room.b, 0.03097264, 'room blue');
        const highlight = blinnPhong(f0, shininessOf(0.3), 0.995, 0.8, new THREE.Color(), 0.5);
        close(highlight.r, 0.14621235855713052, 'highlight red', 1e-9);
        close(highlight.g, 0.08874670029616664, 'highlight green', 1e-9);
        close(highlight.b, 0.03128104203520276, 'highlight blue', 1e-9);
    });
});
