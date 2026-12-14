import unittest

from app.drawing_domain import (
    DRAWING_SCHEMA_VERSION,
    PANEL_TYPES,
    SHAPE_CONTRACTS,
    DrawingValidationError,
    build_glass_items_from_drawing,
    normalize_drawing_payload,
)


class DrawingDomainTests(unittest.TestCase):
    def test_every_panel_type_has_a_contract(self):
        self.assertEqual(PANEL_TYPES, set(SHAPE_CONTRACTS))

    def test_normalizes_legacy_board_and_quantity(self):
        drawing = normalize_drawing_payload({
            "boards": [{"kind": "board", "type": "standard", "width": 688, "height": 2053, "quantity": 2}]
        })
        self.assertEqual(drawing["schema_version"], DRAWING_SCHEMA_VERSION)
        self.assertEqual(drawing["boards"][0]["kind"], "panel")
        self.assertEqual(drawing["quantity"], 2)

    def test_standard_glass_uses_uniform_inset(self):
        drawing = {"boards": [{
            "kind": "panel", "type": "standard", "width": 688, "height": 2053,
            "inset": 115, "topGap": 150, "bottomGap": 650,
        }]}
        item = build_glass_items_from_drawing(drawing)[0]
        self.assertEqual(item["width"], "455")
        self.assertEqual(item["total_h"], "1250")

    def test_horn_glass_height_is_total_minus_top_gap(self):
        drawing = {"boards": [{
            "kind": "panel", "type": "horn", "width": 800, "height": 2000,
            "topGap": 20, "hornFoot": 10,
        }]}
        item = build_glass_items_from_drawing(drawing)[0]
        self.assertEqual(item["width"], "780")
        self.assertEqual(item["total_h"], "1980")

    def test_holes_and_double_round_generate_all_glass_parts(self):
        holes = build_glass_items_from_drawing({"boards": [{
            "kind": "panel", "type": "holes", "width": 700, "height": 2000,
            "holeCount": 3, "holeSize": 180,
        }]})
        double_round = build_glass_items_from_drawing({"boards": [{
            "kind": "panel", "type": "doubleRound", "width": 688, "height": 2053,
            "inset": 150, "doubleRoundTopGap": 200,
            "doubleRoundBottomGap": 200, "doubleRoundGap": 200,
        }]})
        self.assertEqual(len(holes), 3)
        self.assertEqual(len(double_round), 2)

    def test_small_board_has_no_glass(self):
        items = build_glass_items_from_drawing({"boards": [{
            "kind": "panel", "type": "small", "width": 700, "height": 500,
        }]})
        self.assertEqual(items, [])

    def test_unknown_shape_is_rejected(self):
        with self.assertRaises(DrawingValidationError):
            normalize_drawing_payload({
                "boards": [{"kind": "panel", "type": "mystery", "width": 1, "height": 1}]
            })


if __name__ == "__main__":
    unittest.main()

