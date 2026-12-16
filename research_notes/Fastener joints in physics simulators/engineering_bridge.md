# Engineering models of screwed, bolted and nailed connections, and how they map onto rigid-body / multibody simulation

Scope note: these are research notes as of 16 December 2026. Engine-specific APIs (Gazebo, MuJoCo, PyBullet, Drake, Chrono) are deliberately not covered in detail; they are covered elsewhere. Where a formula is given from general engineering knowledge rather than a fetched source, it is placed under "Inferences" and labeled as such.

---

## 1. Bolted/screwed joints: stiffness, preload, load factor, slip, stripping, failure, and which become simulator parameters

### Takeaway
A preloaded bolted joint reduces to a small set of numbers that map directly onto simulator parameters: axial bolt stiffness k_b and member stiffness k_m (Shigley frustum or VDI 2230 resilience) give the axial spring and the load factor; preload from torque (T = K·F·d, K ≈ 0.2, with large scatter) gives the initial spring force; friction-grip slip force (μ·n·F_clamp) gives the lateral "break-away" threshold; and thread stripping, bolt yield and joint opening give axial break limits. VDI 2230 Part 1 is still the November 2015 edition; the only newer VDI 2230 document found is a July 2024 draft of Part 3 (assembly and friction).

### Cited Findings

**Standard editions / status**
- VDI 2230 Part 1, "Systematic calculation of highly stressed bolted joints – Joints with one cylindrical bolt", is listed by DIN as the current technical rule, edition 2015-11 — [DIN listing](https://www.din.de/en/wdc-beuth:din21:242566299); [VDI page](https://vdi.de/en/home/vdi-standards/details/vdi-2230-blatt-1-systematic-calculation-of-highly-stressed-bolted-joints-joints-with-one-cylindrical-bolt)
- No draft or newer edition of VDI 2230 Part 1 was found. The only recent VDI 2230 draft found is Part 3 ("information on the safe assembly of bolted joints"), dated July 2024, with its objection period ending 31 Dec 2024. It adds assembly methods and influencing factors, mainly friction, to the Part 1/Part 2 calculation — [DIN Media draft VDI 2230 Blatt 3](https://www.dinmedia.de/de/technische-regel-entwurf/vdi-2230-blatt-3/379602345); [VDI 2230 Blatt 3 page](https://vdi.de/richtlinien/details/vdi-2230-blatt-3-systematic-calculation-of-highly-stressed-bolted-joints-information-on-the-safe-assembly-of-bolted-joints)
- VDI 2230 Part 2 covers multi-bolted joints — [FVA documentation of VDI 2230 implementation](https://doc.fva-service.de/90/en/root-bolt-connection.html)

**Stiffness and joint diagram (Shigley)**
- Shigley defines the joint constant C = k_b/(k_b + k_m), the fraction of the external load carried by the bolt. Typical bolts carry about 15–25% of the external load, and a design target of about 0.2 is suggested — [KU Joint Stiffness notes](https://mysite.ku.edu.tr/wp-content/uploads/sites/352/2023/07/Joint_Stiffness.pdf); [ITU Shigley Ch. 8 slides](https://web.itu.edu.tr/~halit/Makel/Ch_8_slides_m.pdf)
- The bolt is modeled as a uniform bar in tension (k = AE/L). Threaded and unthreaded portions act as springs in series — [ITU Shigley Ch. 8 slides](https://web.itu.edu.tr/~halit/Makel/Ch_8_slides_m.pdf); [Princeton MAE322 bolts notes (Scribd copy)](https://www.scribd.com/document/486975080/MAE322Bolts2-pdf)
- The clamped members are modeled as two frusta (cones) spreading from under the head and nut toward the mid-grip, typically with half-apex angle α = 30°, combined in series. A third frustum is added when the plates differ in thickness or material — [ITU Shigley Ch. 8 slides](https://web.itu.edu.tr/~halit/Makel/Ch_8_slides_m.pdf); [COMSOL Structural Mechanics theory, bolt stiffness](https://doc.comsol.com/6.4/doc/com.comsol.help.sme/sme_ug_theory.06.099.html)

**VDI 2230 load factor and preload chain**
- VDI 2230 links assembly and service conditions through the required clamp force, tightening scatter, elastic deformation (resiliences δ_S of the bolt and δ_P of the clamped parts), preload loss, and attainable assembly preload — [FVA VDI 2230 documentation](https://doc.fva-service.de/80/en/root-bolt-connection.html); [Hexagon VDI 2230 review](https://hexagon.de/rs/review%20design%20guideline%20VDI2230fda.pdf)
- Load factor: Φ = n·(δ_P** + δ_PZu)/(δ_S + δ_P*), where n is the load-introduction factor. The additional bolt force is F_SA = Φ·F_A and the clamped-part relief is F_PA = (1 − Φ)·F_A — [FVA VDI 2230 documentation](https://doc.fva-service.de/90/en/root-bolt-connection.html)
- The required minimum clamp load F_Kerf covers three things: friction grip against transverse load (F_KQerf), sealing, and preventing joint opening — [FVA VDI 2230 documentation](https://doc.fva-service.de/90/en/root-bolt-connection.html)
- Minimum assembly preload: F_Mmin = F_Kerf + (1 − Φ)·F_Amax + F_Z + ΔF_Vth, where F_Z is the embedding (settling) loss and ΔF_Vth is a thermal term. The tightening factor α_A = F_Mmax/F_Mmin captures the scatter of the tightening method. Minimum residual clamp load: F_KRmin = F_Mzul/α_A − (1 − Φ)·F_Amax − F_Z − ΔF_Vth — [FVA VDI 2230 documentation](https://doc.fva-service.de/90/en/root-bolt-connection.html)
- Assembly stress (tension plus thread torsion) is commonly limited to 90% of the bolt's minimum yield strength. A surface-pressure check under the head or nut is also part of the procedure — [FVA VDI 2230 documentation](https://doc.fva-service.de/90/en/root-bolt-connection.html)
- Embedding of all joining surfaces occurs after tightening and brief operation, so a preload loss F_Z has to be allowed for — [FVA VDI 2230 documentation](https://doc.fva-service.de/80/en/root-bolt-connection.html)

**Preload from tightening torque**
- T = K·F·d (the short-form torque–tension equation). The nut factor K is fitted to experiments, not derived from first principles — [Machine Design: understanding nut factor](https://www.machinedesign.com/fasteners/understanding-nut-factor-threaded-fastener-torque-tension-relationship)
- A friction-based breakdown gives T = F·d·(0.022 + 0.53·μ_thread + 0.63·μ_bearing). The three terms are the thread helix, thread friction and under-head friction — [Cambridge "Preload and its control" notes](https://www-mdp.eng.cam.ac.uk/web/library/enginfo/textbooks_dvd_only/DAN/threads/preload/preload.html)
- With a friction coefficient of about 0.15, K ≈ 0.20 — [Wikipedia: Bolted joint](https://wikipedia.com/wiki/Shear_joint)
- Variations in friction strongly affect preload, and careful torque-wrench calibration does little to improve preload accuracy — [Cambridge preload notes](https://www-mdp.eng.cam.ac.uk/web/library/enginfo/textbooks_dvd_only/DAN/threads/preload/preload.html)
- K has been reported to vary by about 300% — [Assembly Magazine: dissecting the nut factor](https://www.assemblymag.com/articles/86260-fastening-threads-dissecting-the-nut-factor)
- Torque-wrench preload accuracy is about ±35% for unlubricated bolts — [Machine Design: preload calculation](https://www.machinedesign.com/archive/preload-calculation-makes-or-breaks-joint); [Wikipedia: Bolted joint](https://wikipedia.com/wiki/Shear_joint)

**Slip (friction-grip) limit — steel structures (EN 1993-1-8)**
- Design slip resistance per bolt: F_s,Rd = k_s·n·μ·(F_p,C − 0.8·F_t,Ed)/γ_M3 (EN 1993-1-8 cl. 3.9, Eq. 3.8). Preload: F_p,C = 0.7·f_ub·A_s (Eq. 3.7). k_s = 1 for normal round holes and 0.63 for slotted holes. μ is the slip factor of the surface class (Table 3.7) — [IDEA StatiCa: check of bolts and preloaded bolts](https://www.ideastatica.com/support-center/check-of-bolts-and-preloaded-bolts-according-to-eurocode)
- γ_M3 = 1.25 at the ultimate limit state and γ_M3,ser = 1.1 at serviceability (National Annex values) — [ArcelorMittal Orange Book: bolts & welds](https://orangebook.arcelormittal.com/node/170)
- f_ub = 800 MPa for grade 8.8 and 1000 MPa for grade 10.9 — [TU Delft repository thesis](https://repository.tudelft.nl/file/File_ad069b26-01d1-432f-8ba1-2d55e8da8547?preview=1)
- The slip-factor rules are for carbon steel. Stainless steel needs separate test data (SIROCO project) — [SIROCO project](https://www.uni-due.de/iml/siroco)

**Thread stripping**
- Alexander's analytical model (ASTM STP, 1975) predicts the assembly strength and its failure mode: bolt-thread stripping, nut-thread stripping, or bolt breaking — [ASTM STP 36554S](https://store.astm.org/stp36554s.html); [Thread stripping calculation example](https://groups.google.com/g/arerrena/c/put2YpUm_Bw)
- Stripping force F_s = τ·A_th, with separate shear areas for the external thread (bolt) and the internal thread (nut or tapped hole). The threads inside a 90° countersink contribute only about 40% of the strength of plain engaged threads — [Thread stripping calculation example](https://groups.google.com/g/arerrena/c/put2YpUm_Bw)
- AISC Steelwise reports that the ratio of external to internal thread stripping area is 0.70–0.77, and uses F_SU = F_U/√3 as the shear ultimate — [AISC Steelwise (Sept 2016)](https://www.aisc.org/globalassets/modern-steel/archives/2016/09/steelwise_2.pdf)
- Nord-Lock gives guidance on the thread engagement needed in tapped holes to avoid stripping — [Nord-Lock: thread engagement in tapped hole](https://www.nord-lock.com/de-de/learnings/verschraubungstipps/2011/thread-engagement-in-tapped-hole-avoid-stripped-thread/)

**Loosening and preload loss mechanisms (relevant to "degrading" joints in simulation)**
- Nord-Lock (in Simcenter 3D Motion work) names two main sources of joint weakness: spontaneous self-loosening under vibration and dynamic loading, and slackening from preload loss due to settling and relaxation — [Siemens Simcenter blog, 15 Oct 2018](https://blogs.sw.siemens.com/simcenter/the-multibody-dynamics-of-bolts/)

### Inferences
- **How each quantity maps onto a simulator parameter.** This is a synthesis, not taken from a single source.
  - Axial stiffness of the joint pair: k_b in parallel with k_m for loads below separation. The bolt sees only Φ (≈ C) of an external load until the joint opens. After separation the joint stiffness drops to k_b alone. A simulator can capture this with an axial spring whose stiffness is piecewise: k_b + k_m before opening, k_b after.
  - Initial spring offset: the preload F_V. In a penalty or soft-constraint engine this means a spring rest length shortened by F_V/k_b (bolt) and F_V/k_m (members).
  - Lateral (shear) behaviour before slip: sticking friction. Treat it as a stiff spring or a hard weld up to F_slip = μ·n_interfaces·F_clamp,min.
  - Lateral behaviour after slip: a Coulomb slider, then bearing on the bolt shank once the hole clearance closes. This is the "pinning" that Sandia's RIPP model adds (see Q2).
  - Break thresholds: axial = min(bolt yield or ultimate on A_s, thread stripping F_s, separation if a clamp-force requirement such as sealing is the criterion). Lateral = slip force (serviceability), then bearing or shear of the shank (ultimate). Torsional = slip torque ≈ μ·F_clamp·r_eff of the contact annulus.
- Because K scatter (±25–35%) feeds straight into F_slip and the opening load, a simulator should use the *minimum* preload (F_Mmax/α_A minus embedding losses) for slip and opening checks, and the *maximum* preload for bolt-strength checks. This is the same min/max split VDI 2230 makes.
- The EN 1993-1-8 term 0.8·F_t,Ed shows that external tension reduces slip resistance. So a simulator's slip threshold should be updated online from the instantaneous axial load, not fixed.

### Gaps
- The exact text of the Shigley frustum equation and of the VDI 2230 resilience formulas (δ_S for head, shank, thread and nut; δ_P with the substitute cone/sleeve) was not obtained from a primary source. The worked example in Q7 uses the frustum formula from memory of Shigley and should be checked.
- No public information was found on whether VDI 2230 Part 3 has been published as a final (non-draft) guideline since the July 2024 draft, or on any planned revision of Part 1.
- The EN 1993-1-8 slip-factor values per surface class (Table 3.7) were not confirmed from a fetched source. The second-generation EN 1993-1-8 (prEN/EN 1993-1-8:2024/2025) status and its changes to slip-resistant connections were not verified.
- No reliable source was found for a numeric shear (tangential) contact stiffness of a friction-grip interface before slip.

---

## 2. Multibody practice: bushings, 6-DOF spring-dampers, and hysteretic micro-slip models (Iwan, LuGre/Dahl, Bouc-Wen, Valanis); Sandia joint-mechanics literature

### Takeaway
In commercial multibody codes a bolted joint is most often a linear 6-DOF bushing, sometimes with a "mount stiffness" in series for the local flexibility of the structure. Higher fidelity uses 3-D contact with friction, preload and bolt-shank pinning, or flexible-body substructures. For micro-slip damping, the Sandia four-parameter Iwan model (Segalman) is the benchmark. Bouc-Wen is much faster to integrate but cannot reproduce power-law damping at low amplitude. The reference text is Brake (ed.), *The Mechanics of Jointed Structures* (Springer, 2018).

### Cited Findings

**Bushings / spring-dampers in multibody codes**
- Adams (Altair help): a bushing can include a "mount stiffness". This is the combined local structural stiffness of the I and J bodies, placed in series with the bushing so that both carry the same force. When the bodies are rigid, the structural deflection has to be estimated separately. Mount stiffness is not needed when the bodies are modeled as flexible bodies — [Altair help 2022: bushing model mount stiffness](https://2022.help.altair.com/2022/hwsolvers/altair_help/topics/tools/bushing_model_mount_stiffness_ms_r.htm); [Altair help 2021](https://2021.help.altair.com/2021/hwdesktop/altair_help/topics/tools/bushing_model_mount_stiffness_ms_r.htm)
- Ansys Mechanical has a "Bushing" joint type, a 6-DOF spring-damper between two bodies — [Ansys help: Bushing joint](https://ansyshelp.ansys.com/public/Views/Secured/corp/v242/en/wb_sim/ds_Joints_types_bushing.html)
- SIMULIA study of a suspension control-arm bushing that is coupled to a bolted joint. Modeling the bolt with beam or solid elements was much more accurate than a simplified bushing connector. A clearance above about 0.5 mm between the bushing and the bolt shank or bracket hole reduced stiffness and caused deviation from test data — [3DS bushing connector suspension modeling paper (2023)](https://www.3ds.com/assets/invest/2023-11/bushing-connector-suspension-modeling-12.pdf)
- Sandia used Adams with 3-D contact at bolted interfaces to capture macroslip. The model included static and dynamic friction, preload, and the pinning effect of the bolt shank striking the through-hole wall, with substructures for component flexibility. It was validated on a simplified aerospace structure — [Sandia: A method to capture macroslip at bolted interfaces (2015)](https://sandia.gov/research/publications/details/a-method-to-capture-macroslip-at-bolted-interfaces-2015-10-01)

**Iwan family (Sandia)**
- Segalman's four-parameter Iwan model (Sandia, 2002) builds on Iwan's parallel-series Jenkins framework. It regularizes the joint interface into a single degree of freedom. Its parameters are {F_S, K_T, χ, β}: F_S is the macroslip force, K_T is the joint tangential stiffness, and χ and β shape the micro-slip power law. The parameters are identified from low-load stiffness, the force needed to start macroslip, and measured energy dissipation per cycle under harmonic loading. The model reproduces the power-law energy dissipation of the micro-slip regime — [Segalman, OSTI 805877](https://www.osti.gov/biblio/805877); [UNT digital library copy](https://digital.library.unt.edu/ark:/67531/metadc734906/m2/1/high_res_d/805877.pdf); [Sandia publication record](https://www.sandia.gov/research/publications/details/a-four-parameter-iwan-model-for-lap-type-joints-2002-11-01/)
- Each joint generally needs its own parameter set — [Wisconsin dissertation](https://asset.library.wisc.edu/1711.dl/AFPNTGLRPTZ2J8A/R/file-bc40d.pdf)
- Brake's Reduced Iwan Plus Pinning (RIPP) model adds bolt pinning (bearing after macroslip) and needs no memory of previous load cycles — [Brake, OSTI 1328414](https://www.osti.gov/servlets/purl/1328414)
- A later paper proposes a five-parameter truncated power-law Iwan variant and a four-parameter model with stiffness continuity, citing deficiencies of the classic form in stiffness continuity and power-law behaviour — [JTAM paper](https://yadda.icm.edu.pl/baztech/element/bwmeta1.element.baztech-d94ee5fc-860d-4f1d-b0e7-055cff6a606b/c/JTAMpdf-143807-70428.pdf)
- Iwan-element joint models are described as the current benchmark, traditionally tuned to measured hysteresis as a function of load amplitude — [Lacayo et al. 2019 (ORBi)](https://orbi.uliege.be/bitstream/2268/333933/1/Lacayo2019.pdf)

**Bouc-Wen, LuGre/Dahl, Valanis**
- Time integration of Bouc-Wen is much more efficient than Iwan. However, Bouc-Wen is limited in reproducing the power-law damping of bolted joints at low amplitudes — [Springer chapter: Bouc-Wen vs Iwan](https://link.springer.com/chapter/10.1007/978-3-030-47626-7_5); [Wisconsin dissertation](https://asset.library.wisc.edu/1711.dl/AFPNTGLRPTZ2J8A/R/file-bc40d.pdf)
- Few studies compare multiple joint models. One cited study compared single-DOF hysteresis loops of six models: Bouc-Wen, Jenkins, Iwan, Dahl, LuGre and elasto-plastic — [NSF PAR paper](https://par.nsf.gov/servlets/purl/10335923)
- Phenomenological models, including Iwan, Valanis and LuGre, are described as easy to integrate into joint structural-dynamics analysis. Valanis parameters have been identified for a bolted lap joint from experimental and numerical frictional dissipation (Abad et al., 2014, Int. J. Mech. Sci.) — [MDPI Machines 12(3):190](https://mdpi.com/2075-1702/12/3/190); [Springer Friction s40544-023-0809-8](https://link.springer.com/10.1007/s40544-023-0809-8)
- The tutorial "Bolted Joints and Tribomechadynamics" cites Bouc (1967), Wen (1976), Iwan (1966) and Segalman's four-parameter Iwan model as the standard joint-hysteresis literature — [Springer: Bolted joints and tribomechadynamics](https://link.springer.com/10.1007/978-3-319-74280-9_48)

**Reference book**
- M.R.W. Brake (ed.), *The Mechanics of Jointed Structures: Recent Research and Open Challenges for Developing Predictive Models for Structural Dynamics*, Springer Cham, © 2018 (eBook July 2017; softcover 2 Aug 2018), DOI 10.1007/978-3-319-56818-8. It covers interface tribology, constitutive modeling of joints, numerical reduction of jointed structures, and uncertainty quantification. Chapters include "The Reduced Iwan Plus Pinning (RIPP) Joint Model", "Modal Iwan Models for Structures with Bolted Joints" and "Stochastic Iwan-Type Models for Joint Variability Modeling" — [Springer link](https://link.springer.com/doi/10.1007/978-3-319-56818-8); [Springer book page](https://www.springer.com/gp/book/9783319568164); [Univ. Patras catalog TOC](https://find.library.upatras.gr/Record/978-3-319-56818-8/Description)

### Inferences
- **Parameterizing a bushing from a bolted-joint calculation.**
  - Axial stiffness = k_b + k_m before opening (from Q1).
  - Lateral stiffness = Iwan K_T. This is the tangential contact stiffness, which is not in VDI 2230 and has to come from test or FEA.
  - Rotational (bending) stiffness ≈ k_m times the second moment of the compressed cone footprint.
  - Torsional stiffness: as for lateral, but on the contact annulus.
  - Breaking thresholds come from Q1.
  - The Adams "mount stiffness" idea shows that the structure around the bolt often dominates compliance when the bodies are rigid.
- Choosing a hysteresis model for a robotics-class simulator:
  - A Dahl/LuGre or single Jenkins (spring plus Coulomb slider) element is the cheapest and already gives slip with a finite pre-slip stiffness.
  - The four-parameter Iwan is the right choice when damping versus amplitude matters, for example in vibration-induced loosening studies.
  - RIPP adds bearing (pinning) after macroslip, which is the key behaviour for a joint whose friction grip is exceeded but which does not fail.
  - The Iwan family needs more state per joint (a distribution of sliders, or a closed-form integral) and tends to be integrated with explicit small steps. That is a cost for real-time robotics engines.
- Macroslip force F_S in Iwan maps directly onto the VDI 2230 / EN 1993-1-8 slip force μ·n·F_clamp. This is the cleanest bridge between the design calculation and the dynamic model.

### Gaps
- Simscape Multibody's Bushing Joint and Chrono's bushing elements were not documented here (engine APIs are out of scope).
- I did not open the Mathis et al. 2020 Applied Mechanics Reviews review of damping models for jointed structures. It is recommended reading but is not cited as a URL here.
- No source was found that gives a validated procedure for computing a full 6×6 bushing stiffness matrix directly from VDI 2230 quantities.

---

## 3. Nailed and screwed timber connections: Eurocode 5 K_ser/K_u, Johansen (EYM), withdrawal (EC5 and NDS), nonlinear load-slip and hysteresis models, second-generation EC5 status

### Takeaway
Eurocode 5 gives closed-form serviceability slip moduli per fastener per shear plane: K_ser = ρ_m^1.5·d^0.8/30 for nails without pre-drilling, and ρ_m^1.5·d/23 for bolts, dowels, screws and pre-drilled nails. These are directly usable as linear lateral spring constants. The Johansen/EYM failure modes give the lateral break force, and withdrawal formulas give the axial pull-out limit. For dynamic or cyclic behaviour, wood shear-wall practice uses the Foschi exponential envelope inside SAWS/CASHEW, or OpenSees Pinching4. The second-generation EN 1995-1-1:2025 was published in late 2025. It moves connections to Chapter 11 and introduces a new withdrawal-strength formulation.

### Cited Findings

**EN 1995-1-1:2004 (first generation) slip modulus**
- Table 7.1 (reproduced as Table 9.2 in the Swedish Wood/Galway handbook) gives K_ser in N/mm per shear plane per fastener:
  - Dowels, bolts (with or without clearance; clearance added separately), screws, and nails with pre-drilling: K_ser = ρ_m^1.5·d/23
  - Nails without pre-drilling: K_ser = ρ_m^1.5·d^0.8/30
  - Staples: K_ser = ρ_m^1.5·d^0.8/80
  - Split-ring type A and shear-plate type B connectors: ρ_m·d_c/2
  - Toothed plates C1–C9: 1.5·ρ_m·d_c/4; C10–C11: ρ_m·d_c/2
  - Units: ρ_m is the mean density in kg/m³, d the fastener diameter in mm

  — [Design of timber structures Vol. 2, Rules and formulas according to Eurocode 5 (Swedish Wood, hosted by Univ. of Galway)](https://www.universityofgalway.ie/media/timberengineeringresearchgroup/Design-of-timber-structures_Volume2_Rules-and-formulas-according-to-Eurocode-5.pdf)
- When the two members have different mean densities, EN 1995-1-1 uses ρ_m = √(ρ_m,1·ρ_m,2) — [Dlubal knowledge base 001876](https://dlubal.com/en/support-and-learning/support/knowledge-base/001876)
- The slip modulus is a mean value for the serviceability limit state. EC5 gives simplified rules for it — [Chalmers paper](https://research.chalmers.se/publication/525380/file/525380_Fulltext.pdf)

**Johansen / European Yield Model (EN 1995-1-1:2004 §8.2)**
- The characteristic lateral capacity per shear plane per fastener, F_v,Rk, is the minimum over the failure modes: six for single shear (a–f) and four for double shear (g–k). The modes cover embedment failure of either member, and one or two plastic hinges in the fastener. Inputs:
  - t_i: member thickness or penetration
  - f_h,i,k: embedment strength
  - d: fastener diameter
  - M_y,Rk: fastener yield moment
  - β: ratio of embedment strengths
  - F_ax,Rk: withdrawal capacity, which adds the rope effect F_ax,Rk/4

  — [Swedish Wood/Galway handbook §10.2](https://www.universityofgalway.ie/media/timberengineeringresearchgroup/Design-of-timber-structures_Volume2_Rules-and-formulas-according-to-Eurocode-5.pdf)
- The rope-effect contribution F_ax,Rk/4 is capped as a percentage of the yield-theory term:

  | Fastener | Cap |
  |---|---|
  | Round nails | 15% |
  | Square and grooved nails | 25% |
  | Other nails | 50% |
  | Screws | 100% |
  | Bolts | 25% |
  | Dowels | 0% |

  — [Swedish Wood/Galway handbook §10.2](https://www.universityofgalway.ie/media/timberengineeringresearchgroup/Design-of-timber-structures_Volume2_Rules-and-formulas-according-to-Eurocode-5.pdf)
- Nail embedment strength without pre-drilling: f_h,k = 0.082·ρ_k·d^−0.3 N/mm² (EN 1995-1-1 Eq. 8.15). For ρ_k = 350 kg/m³ and d = 3.1 mm this gives 20.4 N/mm² — [structuralbasics.com worked example](https://www.structuralbasics.com/?p=6714)
- Pre-drilling is required if ρ_k > 500 kg/m³ or d > 6 mm, with the pre-drilled hole no larger than 0.8d — [Swedish Wood/Galway handbook §10.4](https://www.universityofgalway.ie/media/timberengineeringresearchgroup/Design-of-timber-structures_Volume2_Rules-and-formulas-according-to-Eurocode-5.pdf)

**Withdrawal (axial) — EC5 2004**
- Smooth-nail withdrawal strength: f_ax,k = 20·10⁻⁶·ρ_k² N/mm² (Eq. 8.25), using the lower density of the two members. For ρ_k = 350 kg/m³ this gives 2.45 N/mm². The penetration must be ≥ 12d — [structuralbasics.com worked example](https://www.structuralbasics.com/?p=6714)
- Nails loaded permanently or long-term in axial direction must be threaded. Nails in end grain are considered unable to carry axial load. For nails other than smooth nails, f_ax,k and f_head,k should be determined by tests (EN 1382, EN 1383, EN 14358) and in practice are taken from manufacturers' Declarations of Performance — [Swedish Wood/Galway handbook §10.4.3](https://www.universityofgalway.ie/media/timberengineeringresearchgroup/Design-of-timber-structures_Volume2_Rules-and-formulas-according-to-Eurocode-5.pdf)
- The capacity of axially loaded screws is the minimum of three modes: (1) withdrawal of the threaded part (EC5 formula valid for 6 mm ≤ d ≤ 12 mm and 0.6 ≤ d_1/d ≤ 0.75, α ≥ 30° to grain), (2) pull-through of the head, and (3) tensile failure of the screw — [Swedish Wood/Galway handbook §10.6.2](https://www.universityofgalway.ie/media/timberengineeringresearchgroup/Design-of-timber-structures_Volume2_Rules-and-formulas-according-to-Eurocode-5.pdf)

**Withdrawal — US NDS (AWC)**
- Nail and spike reference withdrawal value: W = 1380·G^(5/2)·D lb per inch of penetration (D in inches, G = specific gravity). Lag screw: W = 1800·G^(3/2)·D^(3/4) lb per inch of thread penetration. Total W = w × penetration — [NDS-based worksheet (Scribd)](https://www.scribd.com/document/467022983/VALUE); [Missouri S&T course page: nail withdrawal](https://web.mst.edu/jthomas/classes/5260/concept/12/12/index.html); [Residential Structural Design Guide excerpt](https://uop.edu.jo/PDF%20File/uop%20uop%20[Architecture_Ebook]_Residential_Structural_Design_Guide_2000_-_PDR-20490_Part191.pdf)
- These provisions sit in NDS 2018 Chapter 12 (dowel-type fasteners); older editions number the chapter 11 — [AWC NDS 2018 with Commentary, Chapter 12](https://awc.org/wp-content/uploads/2021/10/AWC_NDS2018-withCommentary_20210928_AWCWebsite_Chapter12.pdf)
- The NDS gives no withdrawal method for deformed-shank nails (per the Residential Structural Design Guide) — [Residential Structural Design Guide excerpt](https://uop.edu.jo/PDF%20File/uop%20uop%20[Architecture_Ebook]_Residential_Structural_Design_Guide_2000_-_PDR-20490_Part191.pdf)

**Nonlinear load-slip and hysteresis models**
- Foschi's papers are the foundation: "Load-slip characteristics of nails" (1974) and Foschi and Bonac (1977) on common nails — [Wood and Fiber Science: sheathing nail bending-yield stress and cyclic shear walls](https://wfs.swst.org/index.php/wfs/article/view/2084)
- The SAWS model (Stewart, modified by Folz & Filiatrault 2001) uses an exponential envelope based on Foschi with polygonal unloading/reloading paths. It has ten parameters, the fewest among the models compared in one study. It was the only model that missed the <7% error target on strength capacity — [Porto IRF2018 paper](https://fe.up.pt/irf/Proceedings_IRF2018/data/papers/7259.pdf)
- The OpenSees SAWS uniaxial material takes F0 (intercept strength), FI (pinched intercept), DU (displacement at ultimate), S0 (initial stiffness), R1–R4 (stiffness ratios) and α, β (degradation) — [OpenSees wiki: SAWS Material](https://opensees.berkeley.edu/wiki/index.php/SAWS_Material)
- SAWS parameters have been identified from single-nail tests (2.8 mm nail; Gattesco & Boem 2016) for sheathing-to-framing connections — [Engineering Structures paper (Univ. Trieste repository)](https://arts.units.it/retrieve/e2913fdb-ca19-f688-e053-3705fe0a67e0/1-s2.0-S0141029617323088-main.pdf)
- CASHEW (CUREE) does cyclic analysis of wood shear walls. Related work includes a protocol-independent nail-connection algorithm (Li, Foschi & Lam 2012) and cyclic response with shaft friction (Allotey & Foschi 2004) — [ASCE J. Eng. Mech. paper](https://ascelibrary.com/doi/10.1061/%28ASCE%29EM.1943-7889.0001204); [ASCE: Modeling load-slip behavior of nailed joints](https://ascelibrary.com/doi/10.1061/%28ASCE%290899-1561%281992%294%3A4%28385%29)
- OpenSees Pinching4 has been calibrated to monotonic and reverse-cyclic tests of timber connections:
  - Glulam lag-screw bolt connections — [Springer IJAS paper](https://link.springer.com/10.1007/s40091-015-0107-4)
  - CLT hold-downs and angle brackets, with SAWS and Pinching4 both calibrated to mean backbone curves — [16WCEE 2017 paper 1906](https://www.wcee.nicee.org/wcee/article/16WCEE/WCEE2017-1906.pdf)
- The main difficulty in hysteresis modeling is calibrating the degradation parameters to fit the backbone — [Politecnico di Torino: hybrid hysteresis modelling](https://iris.polito.it/bitstream/11583/2972670/2/Hybrid_hysteresis_modelling.pdf)

**Second-generation Eurocode 5 (status as of Dec 2026)**
- EN 1995-1-1:2025 shows a "standard published" milestone of 19 Nov 2025 and a listed publication date of 16 Dec 2025 — [Genorma: EN 1995-1-1:2025](https://genorma.com/en/standards/en-1995-1-1-2025)
- In the June 2025 JRC workshop the document was still FprEN 1995-1-1:2025. The new EN 1995 family is:
  - EN 1995-1-1 (general rules and rules for buildings)
  - EN 1995-1-2 (fire)
  - EN 1995-1-3 (timber–concrete composite, from CEN/TS 19103), which includes load-carrying capacity *and slip modulus* of dowel-type, bonded-in-rod and notched connections
  - EN 1995-2 (bridges, revised)
  - EN 1995-3 (Execution, new part, including tolerances in connections)

  — [JRC workshop slides, Dietsch/Frangi/Schenk, 3–5 June 2025](https://eurocodes.jrc.ec.europa.eu/sites/default/files/2025-08/250603-JRC_Eurocode_5_Dietsch_Frangi_Schenk_website.pdf); [JRC event page](https://eurocodes.jrc.ec.europa.eu/events/second-generation-eurocode-en-1995-eurocode-5-design-timber-structures-key-changes)
- Connections move from Chapter 8 (2004) to Chapter 11 (2025):
  - 11.2: resistance of a single dowel-type fastener (withdrawal, head pull-through, tension, compression/buckling)
  - 11.3: connection design, including n_ef, overlapping fasteners and the slip modulus (Figure 11.14)
  - 11.4: spacings
  - 11.5–11.6: brittle failure modes parallel and perpendicular to grain
  - 11.11: carpentry connections (mortise-and-tenon, dovetail)
  - Annex F.4: connections with interlayers

  The materials table references EADs for ring-shank nails (EAD 130287) and self-tapping screws and threaded rods (EAD 130033/130118) — [JRC workshop slides](https://eurocodes.jrc.ec.europa.eu/sites/default/files/2025-08/250603-JRC_Eurocode_5_Dietsch_Frangi_Schenk_website.pdf)
- New withdrawal formulation (FprEN 1995-1-1:2025 Formula 11.3 and Table 11.2):
  - F_w,k = π·d·l_w·f_w,k for nails, screws, rods with wood-screw thread and bonded-in rods; F_w,k = 2·d·l_w·f_w,k for staples
  - f_w,k = k_screw·k_w·k_mat·(ρ_k/350)^k_ρ·d^−0.33, with k_screw = 8.2 (or from an ETA)
  - k_w = 1.0 for 30° ≤ ε ≤ 90°, and 0.3 + 0.7·ε/30° for ε < 30°
  - k_mat = 1, or 1 + ln(n_p)/12 ≤ 1.15 for PL and CL
  - k_ρ = 0.7 for softwood at ε ≤ 5°, 1.1 for softwood at 5° < ε ≤ 90°, and 1.6 for hardwood
  - The slide notes that the withdrawal strength f_w,k is not the same as the old withdrawal parameter f_ax,k

  — [JRC workshop slides, slides 27–28](https://eurocodes.jrc.ec.europa.eu/sites/default/files/2025-08/250603-JRC_Eurocode_5_Dietsch_Frangi_Schenk_website.pdf)
- EN 1995-1-2:2025 (fire) introduces k_fi factors for connections: 1.15 for laterally loaded fasteners with wood or panel side members, 1.05 with steel side members, and 1.05 for axially loaded fasteners — [JRC workshop slides, slide 48](https://eurocodes.jrc.ec.europa.eu/sites/default/files/2025-08/250603-JRC_Eurocode_5_Dietsch_Frangi_Schenk_website.pdf)
- A TUM project page had earlier expected EN 1995-1-1 to be available on 01.08.2025, so the timeline slipped by a few months — [TUM project description KB_EC5](https://www.cee.ed.tum.de/fileadmin/w00cbe/hbb/04_Forschung/01_Laufende_Forschungsprojekte/02_Kurzbeschreibungen/KB_EC5.pdf)

### Inferences
- K_u = (2/3)·K_ser is the EN 1995-1-1:2004 §2.2.2 rule for the ultimate limit state. For steel-to-timber connections EC5 2004 §7.1(3) allows K_ser to be multiplied by 2.0. Both are general knowledge of the 2004 text and were not verified from a fetched source.
- Mapping to simulator parameters:
  - K_ser is a secant stiffness at roughly 40% of capacity (the EN 26891 definition), so it is a good linear spring for "normal use".
  - K_u (2/3·K_ser) is better for near-ultimate events.
  - For anything with slip reversal (vibration, seismic, robot impacts on a wood frame), use the Foschi/SAWS envelope or Pinching4 instead of a linear spring.
  - Johansen F_v,Rk is the lateral break threshold. F_ax,Rk (withdrawal or pull-through) is the axial break threshold.
  - Combined axial and lateral loading uses the EC5 interaction (§8.3.3 in 2004): linear for smooth nails, quadratic for others.
- Because K_ser scales with ρ_m^1.5, a ±10% density scatter gives roughly ±15% stiffness scatter. Simulator parameters for timber joints should be treated as uncertain inputs.
- The 2025 withdrawal reformulation means parameters derived from the 2004 f_ax,k must not be mixed with the 2025 f_w,k formula.

### Gaps
- The exact EN 1995-1-1:2004 equation text for M_y,Rk (nails: 0.3·f_u·d^2.6 for round nails), the Johansen mode equations and K_u was not retrieved as text. The Galway handbook renders these formulas as images.
- The new 2025 slip-modulus provisions (Figure 11.14) were shown only as a figure in the JRC slides. Whether the K_ser formulas changed numerically in EN 1995-1-1:2025 is not confirmed.
- The national-adoption timeline (Date of Availability, end of coexistence, withdrawal of EN 1995-1-1:2004) was not confirmed from a primary CEN/JRC page. A search summary reported that BSI will withdraw first-generation Eurocodes on 30 March 2028, but no URL was captured, so treat this as unverified.
- The Richard-Abbott formulation for timber connections and CASHEW-specific parameter calibration were not found. I recall commonly reproduced SAWS example values for sheathing nails (S0 ≈ 0.5–0.6 kN/mm, F0 ≈ 0.75 kN) but could not verify them; do not use them without checking Folz & Filiatrault (2001).

---

## 4. Self-tapping screws in thin sheet metal and plastics: pull-out, pull-over, stripping torque

### Takeaway
For cold-formed steel, AISI S100 (Section J4) gives pull-out (thread failure in the far sheet) and pull-over (head pulling through the near sheet) as separate limit states. A 2019 CFSEI study recommends an adjustment factor for pull-out but no change for pull-over. For plastics, there are no codified formulas. Design is driven by supplier guides and testing, built around strip-to-drive torque ratio (≈ 4:1), hole ≈ 0.7·d and engagement of 2–2.5·d.

### Cited Findings
- Pull-over in AISI S100-07 is quoted as P_nov = 1.5·t_1·d'_w·F_u1, where t_1 is the head-side sheet thickness, d'_w the effective washer/head diameter and F_u1 the tensile strength of that sheet. This is a secondhand forum quote — [Eng-Tips thread](https://www.eng-tips.com/viewthread.cfm?qid=411037)
- CFSEI/Steel Deck Institute (2019) found that the AISI S100-16 nominal pull-out equation should be revised with an adjustment factor, which increases usable strength for sheets thicker than 0.04 in. For pull-over, the existing S100-16 equations need no revision, though the resistance and safety factors could be revised — [CFSEI RP19-1: Strength of steel-to-steel screw connections](https://cfsei.memberclicks.net/assets/docs/research_report/RP19-1_Strength%20of%20Steel-To-Steel%20Screw%20connections%20-%20Update%20to%20Provisions_s.pdf)
- ICC-ES evaluation reports give tested pull-out and pull-over values for proprietary self-drilling screws, for example EJOT ESR-4849 and ESR-3558 — [EJOT ESR-4849](https://www.ejot.com/medias/sys_master/icc-evaluation-service-bf/icc-evaluation-service-bf/h84/h3b/9396114423838/EJOT-report-esr-4849-EN.pdf); [ICC-ES ESR-3558](https://icc-es.org/wp-content/uploads/report-directory/ESR-3558.pdf)
- The Aluminum Design Manual gives a screw pull-out form with φ = 0.50 (LRFD) and Ω = 3.0 for building-type structures — [Aluminum Association ADM2015 errata](https://www.aluminum.org:443/sites/default/files/2021-10/ADM2015Errata%238.pdf)
- Plastics:
  - The strip-to-drive ratio (stripping torque ÷ driving torque) should be about 4:1 for high-volume power-tool assembly — [Engineers Edge: self-tapping screws installation design](https://engineersedge.com/hardware/self_tapping_screws_installation_design_9998.htm)
  - Tapping torque should be about 33% of thread-stripping torque — [TR Fastenings: Plas-Fix 45 installation](https://www.trfastenings.com/Knowledge-Base/Fasteners-for-Plastic/Plas-Fix-45-installation)
  - For higher strip torque, use a hole close to 0.7·d and a thread engagement of 2.0–2.5·d — [Plastite screw guide](https://www.jcfasteners.com/wp-content/uploads/2020/01/Plastite-Screw-Guide.pdf)
  - A free-standing boss gives the lowest pull-out and a boss at a 90° corner the highest. Round, uniform sections reduce stress concentration — [Engineering Product Design: self-tapping screws for plastics](https://engineeringproductdesign.com/knowledge-base/self-tapping-screws-for-plastics)
  - Thread-forming fasteners for plastics (30°/45° flank angles) are marketed as giving higher stripping torque and pull-out, and lower radial boss stress, than standard screws. These are vendor claims — [Stanley Engineered Fastening: threaded fasteners for plastics](https://stanleyengineeredfastening.com/-/media/web/sef/resources/docs/other/threaded_fasteners_for_plastics.ashx); [Machine Design: basics of thread-forming fasteners for plastics](https://machinedesign.com/fastening-joining/article/21831870/the-basics-of-threadedforming-fasteners-for-plastics)
  - Given the range of polymers, testing the specific screw joint is recommended — [Engineering Product Design](https://engineeringproductdesign.com/knowledge-base/self-tapping-screws-for-plastics)

### Inferences
- The AISI S100 pull-out equation is P_not = 0.85·t_c·d·F_u2, where t_c is the lesser of penetration depth and the far-sheet thickness. This is from general knowledge of the specification and was not verified here.
- For a simulator:
  - Pull-out and pull-over give a single axial break force (the minimum of the two, and of screw tension).
  - Shear of a sheet-metal screw joint is governed by tilting and bearing, so a lateral bushing with a break force at the S100 shear capacity is the natural mapping.
- In plastics the joint also creeps and relaxes, so a preload-bearing spring is not constant over time. A simulator should treat plastic-boss screws as low-preload joints whose break thresholds come from tests.

### Gaps
- The full AISI S100-16/S100-24 J4 text (pull-out, pull-over, shear with tilting) was not retrieved. Neither was the Eurocode 3 Part 1-3 (EN 1993-1-3) equivalent for thin-sheet fasteners.
- No analytical stripping-torque or stiffness values for screws in plastics were found. The pull-out formula in the textbook excerpt (Scribd) was not verified.

---

## 5. FEA approaches (bolt pretension, beam/connector, spider RBE2/RBE3, contact/cohesive for nails), and when to hand off from multibody to FEA

### Takeaway
FEA codes apply bolt preload through a "pretension section". In Abaqus this is a cut surface for solid bolts or a point for beam/truss bolts, loaded by force or by length adjustment. In Ansys it is a Bolt Pretension condition on a cylinder face, line body, beam connection or pretension section. FEA is needed when local stresses, contact pressure distribution, prying, gasket or sealing behaviour, or fatigue in the thread root matter. Those are things a lumped spring cannot represent.

### Cited Findings
- Abaqus/Standard simulates assembly loads by adding a cutting surface ("pre-tension section") across the bolt and loading it in tension. For continuum bolts the section is a surface inside the fastener. For beam or truss bolts it reduces to a point (*PRE-TENSION SECTION with ELEMENT and NODE). Two options: apply a force, or adjust the length (tighten until the free length has changed by a given amount) — [Abaqus docs: understanding bolt loads](https://abaqus-docs.mit.edu/2017/English/SIMACAECAERefMap/simacae-c-advboltloadsunderstand.htm); [Abaqus 2016: prescribed assembly loads](https://ceae-server.colorado.edu/v2016/books/usb/pt07ch34s05aus129.html); [Abaqus docs: pretension](https://abaqus-docs.mit.edu/2017/English/SIMACAEPRCRefMap/simaprc-c-pretension.htm)
- Ansys Mechanical (2025 R2 / 2026 R1 help):
  - Bolt Pretension can be scoped to a cylindrical face, a line-body edge, a beam connection or a pretension section
  - Dragging Beam Connection objects onto an environment auto-creates Bolt Pretension; for a beam connection the solver creates two beam elements
  - Body scoping is recommended over surface scoping when the load spans several bodies
  - Bonded contact on the pretensioned cylinder can block pretension deformation

  — [Ansys help v261: Bolt Pretension](https://ansyshelp.ansys.com/public/views/secured/corp/v261/en/wb_sim/ds_Pretension.html); [Ansys help v252](https://ansyshelp.ansys.com/public/views/secured/corp/v252/en/wb_sim/ds_Pretension.html)
- Altair SimLab maps solid pretension sections to Abaqus (*PRE-TENSION SECTION, *CLoad, *Boundary Fixed) and Ansys (SECTYPE PRETENSION, SLOAD) cards — [Altair SimLab: solid pretension](https://help.altair.com/simlab/help/en_us/topics/advanced/boltmodeling/Solid_Pretension.htm)
- A bolt modeled with beam or solid elements reproduces local behaviour much better than a simplified bushing connector (SIMULIA control-arm study) — [3DS bushing connector paper](https://www.3ds.com/assets/invest/2023-11/bushing-connector-suspension-modeling-12.pdf)

### Inferences
- **Hierarchy of bolt idealizations, from cheapest to most detailed.** This is general FE practice; no single source was fetched for the spider or RBE2/RBE3 details.
  1. Rigid tie (RBE2) or distributing coupling (RBE3) "spiders" from the hole edges to a beam (CBAR/CBEAM, or a B31 beam with a pretension point). Cheap. It gives global load paths and bolt force and moment, but no contact.
  2. Beam bolt with a pretension section plus surface-to-surface contact between the plates. Gives prying, separation and slip.
  3. Solid bolt with modeled or smeared threads, contact everywhere, and a pretension section. Gives thread-root stresses, head-contact pressure and stripping.
- **Hand-off rule of thumb (inference):** keep a joint in multibody as a bushing while the joint stays closed and stuck (the joint diagram holds and |F_lateral| < F_slip,min). Hand off to FEA when:
  - (a) the simulation predicts separation or slip near the limits
  - (b) the bolt force needs a stress or fatigue check that depends on bending (prying, eccentric loading). VDI 2230 has an analytical eccentric-loading path, but complex flange geometry needs FEA
  - (c) the joint's flexibility visibly changes global dynamics, so flexible bodies are needed (see Q6)
  - (d) for nailed timber, when the failure mode is splitting or brittle block shear, which EYM does not capture (EC5 2025 §11.5–11.6 now treats brittle modes explicitly)
- The multibody wrench at a bushing gives exactly the load set an FE submodel needs as boundary conditions: axial force, two shears, two bending moments and torsion. One FE run per peak load case is the usual "global multibody → local FE" pattern.

### Gaps
- No vendor document was retrieved on spider (RBE2/RBE3) bolt idealizations, Nastran CBUSH/CFAST, or Abaqus connector elements (CONN3D2, BUSHING/CARTESIAN+CARDAN) for bolts.
- No source was retrieved for cohesive-zone or contact models of nails in timber FE (for example, beam-on-nonlinear-foundation nail models in Abaqus user elements).

---

## 6. Workflows coupling a rigid-body simulator to fastener analysis: wrench extraction + VDI 2230 / Eurocode checks, FMI co-simulation, flexible multibody, robotics simulators for structural loads

### Takeaway
The practical bridge is one-way: run the rigid-body or robotics simulation, extract the 6-component constraint or contact wrench at each fastened interface, resolve it into axial, shear and moment components per fastener, and post-process against VDI 2230 (bolts), EN 1993-1-8 (slip-resistant steel), or EC5/NDS (timber). Full two-way coupling exists in research and commercial multibody/FE ecosystems: FMI 3.0 co-simulation, MBDyn + CalculiX via preCICE, and modal-reduced flexible bodies (Chrono::Modal Craig-Bampton/Herting). No published work was found that uses robotics simulators specifically for fastener design checks. The closest is a MuJoCo benchmark that applies a rupture threshold to joint bending moments.

### Cited Findings
- MuJoCo's documentation states that, because its contact model has a uniquely defined inverse, the applied and contact forces can be recovered from position, velocity and acceleration via inverse dynamics. Contact force cannot be recovered from kinematics alone without the soft-contact model (material deformation) — [MuJoCo documentation: Computation](https://mujoco.readthedocs.io/en/stable/computation/)
- OrchardBench (arXiv 2607.06337, 2026; a GPU-parallel MuJoCo-family apple-orchard benchmark) applies a rupture threshold to the bending moment at a branch/stem joint. It reports that disabling a joint welds the child rather than freeing it, and that editing the model mid-simulation forces a recompile. Its workaround was to zero the broken DOFs' gain and bias rows in place — [OrchardBench, arXiv 2607.06337](https://arxiv.org/pdf/2607.06337)
- FMI co-simulation of multibody systems:
  - Fontana, Morandini & Masarati (Multibody System Dynamics, 2026) describe co-simulation that partitions at interface nodes or joints where motion and loads are exchanged. Their scheme requires exchange of extrapolated data, consistent with FMI 3.0.2's Intermediate Update Mode — [Fontana et al., MSD 2026](https://link.springer.com/article/10.1007/s11044-026-10158-5); [Polimi repository copy](https://re.public.polimi.it/retrieve/84bfd249-a97e-46b6-965b-669a0b2bfbd1/FONTA01-26.pdf)
  - Zhou et al. note that co-simulation of multibody systems with flexible bodies is rarely found in the literature. They partition and exchange generalized coordinates — [Zhou et al. (Polimi repository)](https://re.public.polimi.it/retrieve/e0c31c12-da49-4599-e053-1705fe0aef77/ZHOUP_OA_01-22.pdf)
  - Blochwitz (NAFEMS World Congress 2023) describes FMI for co-simulation coupling Modelica system models with FE-based vehicle models, highlighting FMI 3.0 features such as terminals — [ESI/NAFEMS NWC2023 abstract](https://www.esi-group.com/sites/default/files/prg/box/14496/Abstract_NWC2023_Blochwitz_2.pdf); [NAFEMS NWC23 presentation](https://www.nafems.org/publications/resource_center/nwc23/0455-presentation/)
- Multibody–FE coupling without FMI: Politecnico di Milano integrates the multibody solver MBDyn with the FE solver CalculiX through preCICE — [Polimi CACCC01-25](https://re.public.polimi.it/retrieve/947a47d8-db6e-4c10-bd35-69a887bb3ec6/CACCC01-25.pdf)
- Flexible multibody via modal reduction — Chrono::Modal:
  - ChModalAssembly reduces a set of bodies, links or FEA meshes into a modal superelement (following Sonneville et al. 2021, MSD)
  - Nodes are split into boundary nodes, where joints and forces attach, and internal nodes, which are condensed; internal constraints are folded into the reduction
  - Herting and Craig-Bampton reductions are offered
  - FEA meshes using position-only ChNodeFEAxyz nodes are not supported

  — [Chrono API: ChModalAssembly](https://api.projectchrono.org/classchrono_1_1modal_1_1_ch_modal_assembly.html); [Chrono::Modal reference manual](https://api.projectchrono.org/manual_modal.html); [Chrono 8.0 ChModalAssembly](https://api.projectchrono.org/8.0.0/classchrono_1_1modal_1_1_ch_modal_assembly.html)
- In Adams, the rigid-body vs flexible-body choice decides whether local structural stiffness has to be added to a bushing ("mount stiffness"). It is not needed when the bodies are flexible — [Altair help 2022: mount stiffness](https://2022.help.altair.com/2022/hwsolvers/altair_help/topics/tools/bushing_model_mount_stiffness_ms_r.htm)
- Industrial example: Nord-Lock uses Simcenter 3D Motion with the NX Nastran solver to study stress states, deformation and movement in bolted joints, to validate internal business rules and to investigate failures — [Siemens Simcenter blog, 2018](https://blogs.sw.siemens.com/simcenter/the-multibody-dynamics-of-bolts/)
- Sandia's Adams-based macroslip method uses substructures for component flexibility together with 3-D contact at bolted interfaces — [Sandia 2015](https://sandia.gov/research/publications/details/a-method-to-capture-macroslip-at-bolted-interfaces-2015-10-01)

### Inferences
- **Post-processing workflow (synthesized):**
  1. Model each fastened interface as either (a) a hard weld or fixed joint whose reaction wrench is logged, or (b) a 6-DOF bushing parameterized from Q1/Q3. A bushing gives better load sharing between several fasteners because rigid welds make multi-fastener groups statically indeterminate, with arbitrary load split.
  2. Log the wrench in the joint frame at every step, or the peak and range per cycle for fatigue.
  3. Split it per fastener with the classical bolt-group method: axial = F_z/n ± M·y_i/Σy², shear = F_xy/n plus torsion M_z·r_i/Σr². For timber, use EC5 n_ef for rows of fasteners.
  4. Check:
     - Bolts: F_S,max = F_M,max + Φ·F_A ≤ allowable; F_KR,min ≥ F_Kerf; fatigue stress amplitude σ_a = Φ·ΔF_A/(2A_s) against the VDI 2230 endurance limit. The Φ and F_KR chain is cited in Q1.
     - Steel friction joints: F_v,Ed ≤ F_s,Rd.
     - Timber: F_v,Ed ≤ F_v,Rd = k_mod·F_v,Rk/γ_M, and axial ≤ F_ax,Rd, with interaction.
- Robotics simulators use stiff constraint stabilization, soft contacts and large time steps. Their constraint forces are noisy at impacts and depend on solver settings (in MuJoCo, solref/solimp). For fastener checks, filter wrenches, or use the force from a calibrated compliant element rather than a rigid weld's Lagrange multiplier. Run a time-step and solver-parameter sensitivity study before trusting peaks.
- Breakable fasteners in a robotics simulator: compare the instantaneous wrench against the thresholds in Q1/Q3 and remove or soften the constraint when they are exceeded. OrchardBench shows this is feasible in MuJoCo but needs workarounds to avoid recompiling the model.
- Two-way coupling (FMI or preCICE) is worthwhile only when joint compliance or slip feeds back into the dynamics, for example a slipping joint changing a robot's tool-point accuracy. Otherwise one-way post-processing is enough and much cheaper.

### Gaps
- No peer-reviewed paper was found that uses Gazebo, PyBullet, Drake, MuJoCo or Chrono specifically to estimate fastener loads and check them against VDI 2230 or Eurocode rules. This appears to be an unaddressed niche, though absence of evidence from a limited search is not proof.
- SOFA's use for bolted or nailed joints was not researched within the tool budget.
- No source was found that describes an FMU wrapping a VDI 2230 or EC5 checker.

---

## 7. Typical numerical values: M6–M12 steel bolted joint and a 3–4 mm nail in softwood

### Takeaway
A short-grip M10 grade 8.8 steel joint has an axial bolt stiffness of roughly 0.5–0.8 kN/µm (5–8×10⁸ N/m), a member stiffness about 3–4 times larger, a joint constant of about 0.2, a preload of about 25 kN at about 50 N·m, and a single-interface friction slip force of a few kN. A 3.1 mm smooth nail in C24 softwood has K_ser ≈ 0.7 kN/mm (7×10⁵ N/m) per shear plane, three orders of magnitude softer than the bolt. Its characteristic lateral capacity is about 0.8 kN and its axial withdrawal capacity a few hundred N. These numbers are worked examples (see Inferences), not values copied from a source, except where cited.

### Cited Findings
- EC5 nail slip modulus (no pre-drilling): K_ser = ρ_m^1.5·d^0.8/30 [N/mm] — [Swedish Wood/Galway handbook Table 9.2](https://www.universityofgalway.ie/media/timberengineeringresearchgroup/Design-of-timber-structures_Volume2_Rules-and-formulas-according-to-Eurocode-5.pdf)
- For ρ_k = 350 kg/m³ and d = 3.1 mm: f_h,k = 20.4 N/mm², f_ax,k = 2.45 N/mm². The worked example gives a smooth-nail axial capacity of about 0.42 kN for its geometry — [structuralbasics.com](https://www.structuralbasics.com/?p=6714)
- Typical joint constant C ≈ 0.15–0.25, design target ≈ 0.2 — [KU Joint Stiffness notes](https://mysite.ku.edu.tr/wp-content/uploads/sites/352/2023/07/Joint_Stiffness.pdf); [ITU Shigley slides](https://web.itu.edu.tr/~halit/Makel/Ch_8_slides_m.pdf)
- K ≈ 0.20 at μ ≈ 0.15 — [Wikipedia: Bolted joint](https://wikipedia.com/wiki/Shear_joint)
- F_p,C = 0.7·f_ub·A_s, f_ub = 800 MPa (grade 8.8) — [IDEA StatiCa](https://www.ideastatica.com/support-center/check-of-bolts-and-preloaded-bolts-according-to-eurocode); [TU Delft thesis](https://repository.tudelft.nl/file/File_ad069b26-01d1-432f-8ba1-2d55e8da8547?preview=1)
- NDS nail withdrawal W = 1380·G^(5/2)·D lb/in — [Missouri S&T course page](https://web.mst.edu/jthomas/classes/5260/concept/12/12/index.html)

### Inferences
These are my worked calculations. They use cited formulas where cited above; any input or formula not cited is flagged.

**M10 × 1.5, grade 8.8, two steel plates of 10 mm each (grip l = 20 mm), E = 207 GPa**
- **Bolt stiffness.**
  - Full shank in grip: A_d = 78.5 mm², so k_b = A·E/l = 78.5·207000/20 ≈ 8.1×10⁵ N/mm.
  - Fully threaded grip: A_t ≈ 58 mm² (ISO tensile stress area, not verified here), so k_b ≈ 6.0×10⁵ N/mm.
  - VDI 2230 adds compliance for head and nut engagement, which lowers this further. So take about 0.4–0.8×10⁶ N/mm (4–8×10⁸ N/m).
- **Member stiffness.** Shigley frustum with α = 30° and washer face 1.5d, using the formula k_m = 0.5774·π·E·d / (2·ln[5·(0.5774·l + 0.5·d)/(0.5774·l + 2.5·d)]), recalled from Shigley and not verified in fetched sources: k_m ≈ 2.3×10⁶ N/mm.
- **Joint constant.** C = k_b/(k_b + k_m) ≈ 0.21–0.26, consistent with the cited ~0.2.
- **Preload.**
  - Proof-based: ISO 898-1 proof stress of 580 MPa for 8.8 ≤ M16 (not verified here) gives F_p ≈ 33.6 kN. Shigley's 0.75·F_p for reusable joints gives F_i ≈ 25 kN.
  - EN 1993-1-8 basis: F_p,C = 0.7·800·58 ≈ 32.5 kN.
  - Torque at K = 0.2: T = 0.2·25 kN·0.010 m ≈ 50 N·m. With ±25–35% torque-control scatter, the minimum preload could be about 16–19 kN.
- **Slip force** (one friction interface, μ = 0.2 assumed for dry machined steel, not sourced): F_slip ≈ 0.2·16–25 kN ≈ 3–5 kN.
- **Scaling with diameter.** k_b ∝ d² at fixed grip, and preload ∝ A_t ∝ d². So for M6 (A_t ≈ 20 mm²) preload ≈ 9 kN and k_b ≈ 0.2–0.3×10⁶ N/mm. For M12 (A_t ≈ 84 mm²) preload ≈ 37 kN and k_b ≈ 0.9–1.2×10⁶ N/mm (same 20 mm grip). The A_t values are standard ISO values, not verified here.
- **Ratios for a simulator.** Axial bushing stiffness k_b + k_m ≈ 3×10⁶ N/mm (3×10⁹ N/m) for M10. That is far stiffer than most robot links, which is why robotics engines usually treat such joints as welds and why a soft-constraint value must be capped for numerical stability.

**3.1 mm smooth nail, C24 softwood (ρ_m = 420, ρ_k = 350 kg/m³, from EN 338; values not verified here)**
- **Slip modulus.** K_ser = 420^1.5·3.1^0.8/30 ≈ 8607·2.47/30 ≈ 710 N/mm per shear plane (≈ 7×10⁵ N/m). K_u = 2/3·K_ser ≈ 470 N/mm. For a 4.0 mm nail, K_ser ≈ 870 N/mm. Double these for steel-to-timber under the 2004 rule (see Q3 inference).
- **Lateral capacity.**
  - EYM mode with two plastic hinges, equal members, β = 1. M_y,Rk = 0.3·f_u·d^2.6 = 0.3·600·3.1^2.6 ≈ 3.4×10³ N·mm (2004 formula recalled, not verified).
  - F_v,Rk ≈ 1.15·√(2·M_y,Rk·f_h,k·d) ≈ 1.15·√(2·3411·20.4·3.1) ≈ 0.76 kN. Add up to 15% rope effect, so about 0.8–0.87 kN characteristic.
  - Design value with k_mod = 0.8 and γ_M = 1.3 is about 0.5 kN.
- **Withdrawal.** f_ax,k·d·t_pen = 2.45·3.1·37 (12d) ≈ 0.28 kN characteristic. Smooth nails are weak in withdrawal and EC5 forbids relying on them for permanent axial load.
- **NDS check.** G = 0.42 (SPF) and D = 0.131 in (≈3.3 mm) give W = 1380·0.42^2.5·0.131 ≈ 21 lb per inch of penetration (≈ 3.6 N/mm), an allowable-stress-level reference value.
- **Ratio.** The bolt is roughly 1000 times stiffer axially than the nail is laterally. Nail lateral slip at capacity is several mm (the SAWS DU parameter is typically on the order of 10 mm), so timber joints are both compliant and strongly nonlinear. A linear spring is only valid well below capacity.

### Gaps
- No experimentally measured tangential (lateral) stiffness for a preloaded M6–M12 friction joint was found. That stiffness controls the pre-slip lateral spring and needs test or FE data.
- Measured nail lateral stiffness from tests (as opposed to the EC5 code value) was not retrieved. The literature commonly reports that EC5 K_ser can differ substantially from test values, but no specific source was captured.
- The ISO 898-1 proof loads, ISO tensile stress areas, EN 338 densities and the Shigley frustum formula were used from memory and should be verified before the numbers are quoted as authoritative.
