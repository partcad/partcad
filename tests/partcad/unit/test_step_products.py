#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for 'wrappers/step_products.py': what a STEP file says each product is.

Text in, facts out - no OCCT, so these run everywhere. Each file is the
smallest one the PDM Schema Usage Guide and the CAx-IF practices write the
thing in question as.
"""

import importlib
import os
import sys

import pytest

import partcad as pc


def _load_reader():
    """The reader as the sandbox loads it - beside the other wrappers - and nothing of that left behind.

    The wrappers import each other by their top-level names, so the directory is
    on the path while it loads; then the path and every module the load added are
    put back as they were, so that nothing else this worker runs resolves an
    import differently for this test having been collected.
    """
    wrappers = os.path.join(os.path.dirname(pc.__file__), "wrappers")
    before = set(sys.modules)
    sys.path.insert(0, wrappers)
    try:
        return importlib.import_module("step_products")
    finally:
        sys.path.remove(wrappers)
        for name in set(sys.modules) - before:
            del sys.modules[name]


step_products = _load_reader()

HEAD = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION((''),'2;1');
FILE_NAME('a','',(''),(''),'','','');
FILE_SCHEMA(('AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF'));
ENDSEC;
DATA;
#1=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));
#2=(MASS_UNIT()NAMED_UNIT(*)SI_UNIT(.KILO.,.GRAM.));
#3=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNIT_ASSIGNED_CONTEXT((#1))REPRESENTATION_CONTEXT('',''));
#10=PRODUCT('PN-1001','bolt','A bolt',(#9));
#11=PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE('B','',#10,.BOUGHT.);
#12=PRODUCT_DEFINITION('design',$,#11,#9);
#13=PRODUCT_DEFINITION_SHAPE('',$,#12);
#20=PRODUCT('ASM-1','gearbox','',(#9));
#21=PRODUCT_DEFINITION_FORMATION('1','',#20);
#22=PRODUCT_DEFINITION('design',$,#21,#9);
#30=NEXT_ASSEMBLY_USAGE_OCCURRENCE('1','bolt:1','',#22,#12,$);
"""
TAIL = """ENDSEC;
END-ISO-10303-21;
"""


def read(body=""):
    return step_products.read(HEAD + body + TAIL)


def bolt(found):
    return step_products.of_occurrence(found, 30)


def test_identity_and_where_it_is_placed():
    found = read()
    assert found["root"] == 22
    assert found["occurrences"] == {30: 12}
    assert bolt(found) == {"id": "PN-1001", "name": "bolt", "version": "B", "makeOrBuy": "bought"}
    assert step_products.of_occurrence(found, None) == {"id": "ASM-1", "name": "gearbox", "version": "1"}


def test_categories_and_organizations_by_role():
    found = read("""#40=PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#10,#20));
#41=PRODUCT_RELATED_PRODUCT_CATEGORY('standard',$,(#10));
#50=ORGANIZATION('ACME','Acme Fasteners','');
#51=ORGANIZATION_ROLE('supplier');
#52=APPLIED_ORGANIZATION_ASSIGNMENT(#50,#51,(#11));
#53=ORGANIZATION('X','Gears Inc','');
#54=ORGANIZATION_ROLE('id owner');
#55=APPLIED_ORGANIZATION_ASSIGNMENT(#53,#54,(#20));
""")
    assert bolt(found)["categories"] == ["part", "standard"]
    assert bolt(found)["organizations"] == {"supplier": ["Acme Fasteners"]}
    assert step_products.of_occurrence(found, None)["organizations"] == {"id owner": ["Gears Inc"]}


def test_validation_properties_in_the_units_they_are_stated_in():
    found = read("""#7=DERIVED_UNIT((#8));
#8=DERIVED_UNIT_ELEMENT(#1,3.);
#60=PROPERTY_DEFINITION('geometric validation property','volume of bolt',#13);
#61=MEASURE_REPRESENTATION_ITEM('volume measure',VOLUME_MEASURE(1234.5),#7);
#62=REPRESENTATION('volume',(#61),#3);
#63=PROPERTY_DEFINITION_REPRESENTATION(#60,#62);
#64=PROPERTY_DEFINITION('geometric validation property','centroid of bolt',#13);
#65=CARTESIAN_POINT('centre point',(1.,2.,3.5));
#66=REPRESENTATION('centroid',(#65),#3);
#67=PROPERTY_DEFINITION_REPRESENTATION(#64,#66);
""")
    validation = bolt(found)["validation"]
    assert validation["volume"] == pytest.approx(1234.5)
    assert validation["volumeUnitStated"] is True
    assert validation["centroid"] == pytest.approx([1.0, 2.0, 3.5])
    assert validation["centroidUnitStated"] is True


def test_a_volume_in_cubic_metres_and_a_centroid_in_inches():
    found = read("""#4=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT($,.METRE.));
#5=(CONVERSION_BASED_UNIT('INCH',#6)LENGTH_UNIT()NAMED_UNIT(*));
#6=(LENGTH_MEASURE_WITH_UNIT()MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#1));
#14=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNIT_ASSIGNED_CONTEXT((#5))REPRESENTATION_CONTEXT('',''));
#7=(NAMED_UNIT(*)SI_UNIT($,.CUBIC_METRE.)VOLUME_UNIT());
#60=PROPERTY_DEFINITION('geometric validation property','',#13);
#61=MEASURE_REPRESENTATION_ITEM('volume measure',VOLUME_MEASURE(2.E-6),#7);
#65=CARTESIAN_POINT('centre point',(1.,0.,0.));
#62=REPRESENTATION('',(#61,#65),#14);
#63=PROPERTY_DEFINITION_REPRESENTATION(#60,#62);
""")
    validation = bolt(found)["validation"]
    assert validation["volume"] == pytest.approx(2000.0)
    assert validation["centroid"] == pytest.approx([25.4, 0.0, 0.0])


def test_a_volume_in_a_volume_unit_as_part_41_states_one():
    """'VOLUME_UNIT((...))' is a derived unit of its own: the metre cubed, read as a unit stated."""
    found = read("""#5=(CONVERSION_BASED_UNIT('INCH',#6)LENGTH_UNIT()NAMED_UNIT(*));
#6=(LENGTH_MEASURE_WITH_UNIT()MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#1));
#14=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNIT_ASSIGNED_CONTEXT((#5))REPRESENTATION_CONTEXT('',''));
#90=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT($,.METRE.));
#91=DERIVED_UNIT_ELEMENT(#90,3.);
#7=VOLUME_UNIT((#91));
#60=PROPERTY_DEFINITION('geometric validation property','',#13);
#61=MEASURE_REPRESENTATION_ITEM('volume measure',VOLUME_MEASURE(2.E-6),#7);
#62=REPRESENTATION('volume',(#61),#14);
#63=PROPERTY_DEFINITION_REPRESENTATION(#60,#62);
""")
    validation = bolt(found)["validation"]
    assert validation["volume"] == pytest.approx(2000.0)
    assert validation["volumeUnitStated"] is True


def test_loading_the_reader_leaves_the_import_state_as_it_was():
    """Whatever this worker loaded before, loading the reader adds no module and no path to it."""
    modules, path = dict(sys.modules), list(sys.path)
    assert _load_reader().read is not None
    # The bindings, not only the names: a module replaced under its name is a
    # module another test then imports.
    assert dict(sys.modules) == modules
    assert sys.path == path


def test_what_is_said_of_a_product_is_said_of_each_of_its_definitions():
    """A product with a design and a manufacturing definition: its category and supplier are each's."""
    found = read("""#14=PRODUCT_DEFINITION('manufacturing',$,#11,#9);
#31=NEXT_ASSEMBLY_USAGE_OCCURRENCE('2','bolt:2','',#22,#14,$);
#40=PRODUCT_RELATED_PRODUCT_CATEGORY('standard',$,(#10));
#50=ORGANIZATION('ACME','Acme Fasteners','');
#51=ORGANIZATION_ROLE('supplier');
#52=APPLIED_ORGANIZATION_ASSIGNMENT(#50,#51,(#11));
""")
    for occurrence in (30, 31):
        facts = step_products.of_occurrence(found, occurrence)
        assert facts["categories"] == ["standard"]
        assert facts["organizations"] == {"supplier": ["Acme Fasteners"]}


def test_a_volume_with_no_unit_is_read_in_its_contexts_and_says_so():
    found = read("""#60=PROPERTY_DEFINITION('geometric validation property','',#13);
#61=MEASURE_REPRESENTATION_ITEM('volume measure',VOLUME_MEASURE(10.),$);
#62=REPRESENTATION('volume',(#61),#3);
#63=PROPERTY_DEFINITION_REPRESENTATION(#60,#62);
""")
    validation = bolt(found)["validation"]
    assert validation["volume"] == pytest.approx(10.0)
    assert validation["volumeUnitStated"] is False


def test_density_in_kilograms_per_cubic_metre():
    found = read("""#4=DERIVED_UNIT((#5,#6));
#5=DERIVED_UNIT_ELEMENT(#2,1.);
#6=DERIVED_UNIT_ELEMENT(#1,-3.);
#70=PROPERTY_DEFINITION('material property','density',#12);
#71=MEASURE_REPRESENTATION_ITEM('density',POSITIVE_RATIO_MEASURE(7.85E-6),#4);
#72=REPRESENTATION('density',(#71),#3);
#73=PROPERTY_DEFINITION_REPRESENTATION(#70,#72);
""")
    assert bolt(found)["density"] == pytest.approx(7850.0)


def test_density_written_as_occt_writes_it():
    """OCCT writes its g/cm^3 with the powers wrong ('g^3 cm^2'); the sizes are read, the powers are not."""
    found = read("""#80=(MASS_UNIT()NAMED_UNIT(*)SI_UNIT($,.GRAM.));
#81=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.CENTI.,.METRE.));
#4=DERIVED_UNIT((#5,#6));
#5=DERIVED_UNIT_ELEMENT(#80,3.);
#6=DERIVED_UNIT_ELEMENT(#81,2.);
#70=PROPERTY_DEFINITION('material property','density',#12);
#71=MEASURE_REPRESENTATION_ITEM('density',POSITIVE_RATIO_MEASURE(2.7),#4);
#72=REPRESENTATION('density',(#71),#3);
#73=PROPERTY_DEFINITION_REPRESENTATION(#70,#72);
""")
    assert bolt(found)["density"] == pytest.approx(2700.0)


def test_user_defined_attributes_and_not_the_reserved_ones():
    found = read("""#80=PROPERTY_DEFINITION('user defined attributes','',#12);
#81=DESCRIPTIVE_REPRESENTATION_ITEM('finish','zinc plated');
#82=REPRESENTATION('user defined attributes',(#81),#3);
#83=PROPERTY_DEFINITION_REPRESENTATION(#80,#82);
#84=PROPERTY_DEFINITION('material property','material name',#12);
#85=DESCRIPTIVE_REPRESENTATION_ITEM('material name','Steel');
#86=REPRESENTATION('material name',(#85),#3);
#87=PROPERTY_DEFINITION_REPRESENTATION(#84,#86);
""")
    assert bolt(found)["attributes"] == {"user defined attributes": {"finish": "zinc plated"}}


def test_a_file_with_none_of_it_states_identity_only():
    found = step_products.read(HEAD.replace(".BOUGHT.", ".NOT_KNOWN.") + TAIL)
    assert "makeOrBuy" not in bolt(found)


def test_two_occurrences_mated_by_a_bolted_joint():
    text = HEAD + """#23=PRODUCT('NUT','nut','',(#9));
#24=PRODUCT_DEFINITION_FORMATION('1','',#23);
#25=PRODUCT_DEFINITION('design',$,#24,#9);
#31=NEXT_ASSEMBLY_USAGE_OCCURRENCE('2','nut:1','',#22,#25,$);
#90=PRODUCT_DEFINITION_USAGE_RELATIONSHIP('m1','mated assembly occurrence relationship','',#30,#31);
#91=PROPERTY_DEFINITION('mating types',$,#90);
#92=DESCRIPTIVE_REPRESENTATION_ITEM('bolted joint','');
#93=REPRESENTATION('mating types',(#92),#3);
#94=PROPERTY_DEFINITION_REPRESENTATION(#91,#93);
#95=(BINARY_ASSEMBLY_CONSTRAINT()COAXIAL_ASSEMBLY_CONSTRAINT()EXPLICIT_CONSTRAINT('','',(),()));
""" + TAIL
    found = step_products.matings(text)
    assert found["mated"] == [{"relating": 30, "related": 31, "types": ["bolted joint"]}]
    assert found["constraints"] == {"coaxial_assembly_constraint": 1}


def test_a_product_named_its_part_number_says_nothing_more():
    """FreeCAD writes the name as the id: such a file is read as it always was, without telling nodes apart."""
    plain = HEAD.replace("'PN-1001','bolt','A bolt'", "'bolt','bolt',''").replace(
        "_WITH_SPECIFIED_SOURCE('B','',#10,.BOUGHT.)", "('','',#10)"
    )
    plain = plain.replace("'ASM-1','gearbox'", "'gearbox','gearbox'").replace("FORMATION('1'", "FORMATION(''")
    assert not step_products.informative(step_products.read(plain + TAIL))
    assert step_products.informative(read())
