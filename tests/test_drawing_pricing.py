import unittest

from app.drawing_pricing import calculate_drawing_price


MATERIALS = [
    {
        "name": "8MM铝塑大版", "dw_kind": "board", "unit": "张",
        "unit_price": 215, "process_price": 50,
        "color_prices": {"特殊色": 6},
    },
    {
        "name": "8MM铝塑小板", "dw_kind": "board", "unit": "张",
        "unit_price": 8, "process_price": 30, "color_prices": {},
        "size_limit_mm": 570, "size_extra_price": 22,
    },
    {
        "name": "13*13格条", "dw_kind": "grid", "unit": "米",
        "unit_price": 6, "process_price": 25, "color_prices": {},
        "horn_pair_price": 38,
    },
    {
        "name": "4016光启", "dw_kind": "fixed", "unit": "支",
        "unit_price": 80, "process_price": 120, "color_prices": {"特殊色": 6},
        "assembly_price": 60,
    },
]


class DrawingPricingTests(unittest.TestCase):
    def test_board_quantity_is_independent_and_multiplied(self):
        quote = calculate_drawing_price({"boards": [{
            "kind": "panel", "type": "standard", "materialName": "8MM铝塑大版",
            "width": 688, "height": 2053, "quantity": 2,
        }]}, MATERIALS)
        self.assertEqual(quote["panel_count"], 2)
        self.assertEqual(quote["total"], 530)

    def test_special_customer_keeps_catalog_color_extra(self):
        customer = {
            "is_special": True,
            "material_prices": {
                "8MM铝塑大版": {"unit_price": 200, "process_price": 40},
            },
        }
        quote = calculate_drawing_price({"boards": [{
            "kind": "panel", "type": "standard", "materialName": "8MM铝塑大版",
            "colorName": "特殊色", "width": 688, "height": 2053,
        }]}, MATERIALS, customer)
        self.assertEqual(quote["total"], 246)

    def test_small_board_large_size_extra(self):
        quote = calculate_drawing_price({"boards": [{
            "kind": "panel", "type": "small", "materialName": "8MM铝塑小板",
            "width": 600, "height": 700,
        }]}, MATERIALS)
        self.assertEqual(quote["total"], 60)

    def test_fixed_profile_assembly_is_sixty_per_support(self):
        quote = calculate_drawing_price({"boards": [{
            "kind": "profileArc", "profileCategory": "fixed",
            "profileMaterialName": "4016光启", "width": 723, "rise": 361.5,
            "quantity": 2, "assembled": True,
        }]}, MATERIALS)
        self.assertEqual(quote["profile_support_count"], 2)
        self.assertEqual(quote["total"], 520)

    def test_material_rules_are_not_hardcoded(self):
        materials = [dict(item) for item in MATERIALS]
        materials[-1]["assembly_price"] = 75
        quote = calculate_drawing_price({"boards": [{
            "kind": "profileArc", "profileCategory": "fixed",
            "profileMaterialName": "4016光启", "width": 723, "rise": 361.5,
            "quantity": 1, "assembled": True,
        }]}, materials)
        self.assertEqual(quote["total"], 275)

    def test_horn_grid_uses_fixed_pair_price(self):
        quote = calculate_drawing_price({"boards": [{
            "kind": "panel", "type": "horn", "materialName": "8MM铝塑小板",
            "gridType": "13*13格条", "hasGridBars": True,
            "width": 653, "height": 500, "hornFoot": 0,
        }]}, MATERIALS)
        self.assertEqual(quote["grid_pair_count"], 1)
        self.assertEqual(quote["grid_material"], 38)
        self.assertEqual(quote["grid_process"], 0)
        self.assertEqual(quote["total"], 76)

    def test_discount_is_authoritative_after_flooring(self):
        quote = calculate_drawing_price({
            "boards": [{
                "kind": "panel", "type": "standard", "materialName": "8MM铝塑大版",
                "width": 688, "height": 2053, "quantity": 2,
            }],
            "price_summary": {"discount_total": 500},
        }, MATERIALS)
        self.assertEqual(quote["calculated_total"], 530)
        self.assertEqual(quote["total"], 500)
        self.assertIn("已优惠30元", quote["lines"][-2])


if __name__ == "__main__":
    unittest.main()
