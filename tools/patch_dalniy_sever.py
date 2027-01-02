#!/usr/bin/env python3
"""Patch the VAZ-2105 GLB and its Three.js runtime during the Pages build."""
import json, os, struct, sys
from pathlib import Path

def ident():
    return [[1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]

def matrix(node):
    a = node.get("matrix")
    if a:
        return [[float(a[c*4+r]) for c in range(4)] for r in range(4)]
    t = node.get("translation", [0,0,0]); q = node.get("rotation", [0,0,0,1]); s = node.get("scale", [1,1,1])
    x,y,z,w = map(float,q)
    R = [[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
         [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
         [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]]
    m = ident()
    for r in range(3):
        for c in range(3): m[r][c] = R[r][c]*float(s[c])
        m[r][3] = float(t[r])
    return m

def mul(a,b):
    return [[sum(a[r][k]*b[k][c] for k in range(4)) for c in range(4)] for r in range(4)]

def inv_affine(m):
    a = [row[:3] for row in m[:3]]
    d = (a[0][0]*(a[1][1]*a[2][2]-a[1][2]*a[2][1])
        -a[0][1]*(a[1][0]*a[2][2]-a[1][2]*a[2][0])
        +a[0][2]*(a[1][0]*a[2][1]-a[1][1]*a[2][0]))
    if abs(d) < 1e-12: raise ValueError("Singular GLB transform")
    q = 1.0/d
    r = [
      [(a[1][1]*a[2][2]-a[1][2]*a[2][1])*q,(a[0][2]*a[2][1]-a[0][1]*a[2][2])*q,(a[0][1]*a[1][2]-a[0][2]*a[1][1])*q],
      [(a[1][2]*a[2][0]-a[1][0]*a[2][2])*q,(a[0][0]*a[2][2]-a[0][2]*a[2][0])*q,(a[0][2]*a[1][0]-a[0][0]*a[1][2])*q],
      [(a[1][0]*a[2][1]-a[1][1]*a[2][0])*q,(a[0][1]*a[2][0]-a[0][0]*a[2][1])*q,(a[0][0]*a[1][1]-a[0][1]*a[1][0])*q]]
    out = ident()
    for i in range(3):
        for k in range(3): out[i][k] = r[i][k]
        out[i][3] = -sum(r[i][k]*m[k][3] for k in range(3))
    return out

def store_matrix(node,m):
    node.pop("translation",None); node.pop("rotation",None); node.pop("scale",None)
    node["matrix"] = [m[r][c] for c in range(4) for r in range(4)]

def patch_glb(src,dst):
    b = Path(src).read_bytes()
    magic,ver,_ = struct.unpack_from("<4sII",b,0)
    if magic != b"glTF" or ver != 2: raise ValueError("Expected GLB 2.0")
    jl,jt = struct.unpack_from("<II",b,12)
    if jt != 0x4E4F534A: raise ValueError("Missing GLB JSON chunk")
    j = json.loads(b[20:20+jl]); bo = 20+jl
    bl,bt = struct.unpack_from("<II",b,bo)
    if bt != 0x004E4942: raise ValueError("Missing GLB BIN chunk")
    binary = b[bo+8:bo+8+bl]; nodes = j["nodes"]
    ids = {n.get("name"):i for i,n in enumerate(nodes)}
    root_id = ids["GLTF_SceneRootNode"]; root = nodes[root_id]; children = root.setdefault("children",[])
    parents = {c:p for p,n in enumerate(nodes) for c in n.get("children",[])}
    def rel(idx):
        chain=[]; cur=idx
        while cur != root_id:
            if cur not in parents: raise ValueError("Mirror source is outside GLTF_SceneRootNode")
            chain.append(cur); cur=parents[cur]
        m=ident()
        for k in reversed(chain): m=mul(m,matrix(nodes[k]))
        return m
    pairs = [
      ("WiperPivot_Driver","Cube.070_115","Cube.072_117","WiperArm_Driver","WiperBlade_Driver","driver"),
      ("WiperPivot_Passenger","Cube.071_116","Cube.073_118","WiperArm_Passenger","WiperBlade_Passenger","passenger")]
    for pname,an,bn,agn,bgn,side in pairs:
        ai,bi=ids[an],ids[bn]; am,bm=matrix(nodes[ai]),matrix(nodes[bi]); pi=len(nodes)
        nodes.append({"name":pname,"matrix":[am[r][c] for c in range(4) for r in range(4)],
          "children":[ai,bi],"extras":{"northstudioRole":"windshield-wiper-pivot","side":side,"rotationAxis":"localY"}})
        store_matrix(nodes[ai],ident()); store_matrix(nodes[bi],mul(inv_affine(am),bm))
        nodes[ai]["name"]=agn; nodes[bi]["name"]=bgn
        for k in (ai,bi):
            while k in children: children.remove(k)
        children.append(pi)
    driver_id=ids["Object_56"]; parent_id=ids["Plane.054_32"]; mesh_id=nodes[driver_id]["mesh"]
    nodes[driver_id]["name"]="MirrorGlass_Driver"
    nodes[driver_id].setdefault("extras",{})["northstudioRole"]="side-mirror-glass"
    reflect=[[-1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
    passenger_root=len(nodes); passenger_mesh=passenger_root+1
    pw=mul(reflect,rel(parent_id))
    nodes.append({"name":"MirrorGlass_PassengerRoot","matrix":[pw[r][c] for c in range(4) for r in range(4)],
      "children":[passenger_mesh],"extras":{"northstudioRole":"side-mirror-glass-root","mirroredFrom":"MirrorGlass_Driver"}})
    nodes.append({"name":"MirrorGlass_Passenger","mesh":mesh_id,
      "extras":{"northstudioRole":"side-mirror-glass","mirroredFrom":"MirrorGlass_Driver"}})
    children.append(passenger_root)
    interior_id=ids["Object_208"]; nodes[interior_id]["name"]="MirrorGlass_Interior"
    nodes[interior_id].setdefault("extras",{})["northstudioRole"]="interior-rearview-mirror-glass"
    for mi in (mesh_id,nodes[interior_id]["mesh"]):
        for prim in j["meshes"][mi].get("primitives",[]):
            if "material" in prim: j["materials"][prim["material"]]["doubleSided"]=True
    for name in ("salon1","salon2","salon3","salon4","salon5","salon6","doorcards","chairs"):
        mat=next((m for m in j["materials"] if m.get("name")==name),None)
        if mat:
            pbr=mat.setdefault("pbrMetallicRoughness",{}); pbr["metallicFactor"]=0.0
            pbr["roughnessFactor"]=0.92 if name in ("chairs","doorcards") else 0.86
            mat["doubleSided"]=True
    mat=next((m for m in j["materials"] if m.get("name")=="plastic2"),None)
    if mat:
        pbr=mat.setdefault("pbrMetallicRoughness",{}); pbr["metallicFactor"]=0.0; pbr["roughnessFactor"]=0.82
    ex=j.setdefault("asset",{}).setdefault("extras",{})
    ex["northstudioModelRevision"]="Dalniy Sever VAZ-2105 model cleanup 1"
    ex["northstudioChanges"]=["Grouped original wiper arm/blade parts under two real hinge pivots",
      "Named original mirror panes and added symmetric passenger-side mirror glass",
      "Made cabin upholstery and trim less metallic and more matte"]
    js=json.dumps(j,separators=(",",":"),ensure_ascii=False).encode("utf-8"); js+=b" "*((4-len(js)%4)%4)
    total=12+8+len(js)+8+len(binary)
    with open(dst,"wb") as f:
        f.write(struct.pack("<4sII",b"glTF",2,total)); f.write(struct.pack("<II",len(js),0x4E4F534A)); f.write(js)
        f.write(struct.pack("<II",len(binary),0x004E4942)); f.write(binary)
    print("Corrected VAZ GLB:",dst,os.path.getsize(dst))

def replace_one(s,a,b,label):
    n=s.count(a)
    if n != 1: raise ValueError("HTML patch "+label+": expected 1 match, got "+str(n))
    return s.replace(a,b,1)

def patch_html(src,dst):
    h=Path(src).read_text(encoding="utf-8")
    a=h.index("      function setupRearMirrors(meshEntries) {")
    b=h.index("      function renderRearMirrors() {",a)
    mirror_code = """      function setupRearMirrors(model) {
        carChassis.updateMatrixWorld(true);

        const findReflectivePane = (root, label) => {
          const candidates = [];
          const inspect = (object) => {
            if (!object || !object.isMesh || !object.geometry) return;
            const box = localBoxOf(object);
            if (box.isEmpty()) return;
            const center = box.getCenter(new THREE.Vector3());
            const size = box.getSize(new THREE.Vector3());
            const flatness = Math.min(size.x, size.y) / Math.max(size.z, .001);
            const area = size.x * size.y;
            const expected = label === 'interior'
              ? { x: 0, y: 1.30, z: -.72, width: .32, height: .095 }
              : { x: label === 'left' ? -.88 : .88, y: 1.15, z: -1.16, width: .21, height: .125 };
            const positionalError =
              Math.abs(center.x - expected.x) * 3.2 +
              Math.abs(center.y - expected.y) * 2.2 +
              Math.abs(center.z - expected.z) * 1.3;
            const dimensionError =
              Math.abs(size.x - expected.width) * .42 +
              Math.abs(size.y - expected.height) * .52;
            const panePenalty =
              (size.z > .085 ? (size.z - .085) * 5 : 0) +
              (flatness < 4 ? (4 - flatness) * .22 : 0) +
              (area < .008 ? (.008 - area) * 18 : 0);
            candidates.push({
              mesh: object, center, size, flatness, area,
              score: positionalError + dimensionError + panePenalty
            });
          };
          if (root) root.traverse(inspect);

          // If the named GLB node is a group, select its actual thin glass child.
          // Never pass a Group or mirror housing to the material-binding function.
          if (!candidates.length) {
            for (const entry of allCarMeshes) {
              const box = localBoxOf(entry.mesh);
              if (box.isEmpty()) continue;
              const center = box.getCenter(new THREE.Vector3());
              const size = box.getSize(new THREE.Vector3());
              const near = label === 'interior'
                ? Math.abs(center.x) < .32 && center.y > 1.02 && center.y < 1.56 && center.z > -1.18 && center.z < -.28
                : center.x * (label === 'left' ? -1 : 1) > .58 && Math.abs(center.x) < 1.42 &&
                  center.y > .62 && center.y < 1.72 && center.z > -2.22 && center.z < -.22;
              const thin = Math.min(size.x, size.y) > .045 && Math.max(size.x, size.y) < .78 && size.z < .12;
              if (near && thin) inspect(entry.mesh);
            }
          }
          candidates.sort((left, right) => left.score - right.score);
          const selected = candidates[0] || null;
          if (selected) {
            console.info('Mirror pane candidate', label, selected.mesh.name,
              'score=', selected.score.toFixed(3),
              'center=', selected.center.toArray(),
              'size=', selected.size.toArray(),
              'flatness=', selected.flatness.toFixed(2),
              'candidates=', candidates.length);
          } else {
            console.error('No actual reflective pane mesh found for', label, root?.name || '(no GLB node)');
          }
          return selected;
        };

        const bind = (nodeName, label, yaw, fov, cameraOffset) => {
          const root = model.getObjectByName(nodeName);
          const pane = findReflectivePane(root, label);
          if (!pane) return null;
          const cameraPosition = pane.center.clone().add(cameraOffset);
          const view = createMirrorView(cameraPosition, yaw, label, fov);
          applyRearMirrorTexture(pane.mesh, view);
          pane.mesh.userData.factoryMirrorGlass = true;
          pane.mesh.userData.mirrorContainerName = nodeName;
          return { ...pane, view };
        };

        const interior = bind(
          'MirrorGlass_Interior', 'interior', Math.PI, 82, new THREE.Vector3(0, 0, .035)
        );
        const left = bind(
          'MirrorGlass_Driver', 'left', 2.66, 76, new THREE.Vector3(.026, 0, 0)
        );
        const right = bind(
          'MirrorGlass_Passenger', 'right', -2.66, 76, new THREE.Vector3(-.026, 0, 0)
        );

        if (!interior) console.error('Interior mirror disabled instead of showing a black or floating overlay.');
        if (!left) console.warn('Driver side mirror glass was not found in the corrected GLB.');
        if (!right) console.warn('Passenger side mirror glass was not found in the corrected GLB.');
        console.info('Factory mirror system:', {
          interior: !!interior, driver: !!left, passenger: !!right,
          surfaces: rearMirrorMeshes.length
        });
      }

"""
    h=h[:a]+mirror_code+h[b:]
    a=h.index("      function setupWipers(candidateNodes) {")
    b=h.index("      function bindSteeringMeshGroup(",a)
    wiper_code = """      function setupWipers(model) {
        wiperPivots.length = 0;
        const definitions = [
          { name: 'WiperPivot_Driver', side: -1, index: 0 },
          { name: 'WiperPivot_Passenger', side: 1, index: 1 }
        ];
        for (const definition of definitions) {
          const pivot = model.getObjectByName(definition.name);
          if (!pivot) {
            console.warn('Stock wiper pivot ' + definition.name + ' is missing from the revised GLB.');
            continue;
          }
          wiperPivots.push({
            pivot, side: definition.side, index: definition.index,
            restQuaternion: pivot.quaternion.clone(), axisLocal: new THREE.Vector3(0,1,0)
          });
        }
        console.info('Original GLB wipers configured on real hinge pivots:', wiperPivots.length,
          wiperPivots.map(entry => entry.pivot.name));
      }

"""
    h=h[:a]+wiper_code+h[b:]
    h=replace_one(h,"      const WIPER_MIN_ID = 196, WIPER_MAX_ID = 218;\n","","remove old wiper id constants")
    h=replace_one(h,"        const wiperCandidateRoots = new Set();\n","","remove candidate set")
    block="""          if ((objectId !== null && objectId >= WIPER_MIN_ID && objectId <= WIPER_MAX_ID) ||
              /wiper|windshield.?wiper|dvornik|дворник|стеклоочист/i.test(semanticNames)) {
            wiperCandidateRoots.add(objectNode || obj);
          }
"""
    h=replace_one(h,block,"","remove old wiper heuristic")
    h=replace_one(h,"        setupRearMirrors(allCarMeshes);\n        setupWipers(Array.from(wiperCandidateRoots));",
      "        setupRearMirrors(model);\n        setupWipers(model);","use exact named pivots")
    old="""        if (wipersActive) wiperPhase += dt;
        const wiperAxis = new THREE.Vector3(0, .93, .37).normalize();
        for (let i = 0; i < wiperPivots.length; i++) {
          const entry = wiperPivots[i];
          const pivot = entry.pivot;
          const sideDirection = entry.side < 0 ? 1 : -1;
          const cycleDuration = wipersManual ? 1.38 : 2.05;
          const cycle = ((wiperPhase / cycleDuration + (entry.index % 2) * 0.10) % 1 + 1) % 1;
          const sweep = cycle < 0.43 ? (cycle / 0.43) : cycle < 0.50 ? 1 : cycle < 0.93 ? 1 - ((cycle - 0.50) / 0.43) : 0;
          const easedSweep = sweep;
          const targetAngle = wipersActive ? easedSweep * .64 * sideDirection : 0;
          const targetRotation = new THREE.Quaternion().setFromAxisAngle(wiperAxis, targetAngle);
          pivot.quaternion.copy(targetRotation);
        }
"""
    new="""        if (wipersActive) wiperPhase += dt;
        for (const entry of wiperPivots) {
          const pivot = entry.pivot;
          const sideDirection = entry.side < 0 ? 1 : -1;
          const cycleDuration = wipersManual ? 1.38 : 2.05;
          const cycle = ((wiperPhase / cycleDuration + (entry.index % 2) * 0.10) % 1 + 1) % 1;
          const sweep = cycle < 0.43 ? (cycle / 0.43) : cycle < 0.50 ? 1 : cycle < 0.93 ? 1 - ((cycle - 0.50) / 0.43) : 0;
          const targetAngle = wipersActive ? sweep * .64 * sideDirection : 0;
          const hingeRotation = new THREE.Quaternion().setFromAxisAngle(entry.axisLocal, targetAngle);
          const targetRotation = entry.restQuaternion.clone().multiply(hingeRotation);
          pivot.quaternion.copy(targetRotation);
        }
"""
    h=replace_one(h,old,new,"deterministic local-hinge motor cycle")
    Path(dst).write_text(h,encoding="utf-8")
    print("Patched game HTML:",dst,os.path.getsize(dst))

def main():
    if len(sys.argv)!=4: raise SystemExit("Usage: patch_dalniy_sever.py index.html vaz2105.glb dist/")
    html_src,glb_src,outdir=sys.argv[1:]; Path(outdir).mkdir(parents=True,exist_ok=True)
    patch_html(html_src,Path(outdir)/"index.html")
    patch_glb(glb_src,Path(outdir)/"vaz2105.glb")

if __name__=="__main__": main()
