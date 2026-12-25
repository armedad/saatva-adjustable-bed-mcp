import unittest

from schema import device_schema


class SchemaTests(unittest.TestCase):
    def test_bed_entities(self):
        schema = device_schema()
        self.assertEqual(schema["schema_version"], 1)
        device = schema["devices"][0]
        platforms = {entity["platform"] for entity in device["entities"]}
        self.assertEqual(platforms, {"button", "cover"})
        head = next(entity for entity in device["entities"] if entity["id"] == "head")
        self.assertEqual(head["actions"]["open"]["tool"], "start_head_up")
        self.assertEqual(head["actions"]["stop"]["tool"], "stop")


if __name__ == "__main__":
    unittest.main()
