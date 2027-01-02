"""Run with python tests/housing_areas.py. Local fixture, no download."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import housing


class PriceCoverage(unittest.TestCase):
    def test_added_divisions_and_metros(self):
        areas = {"42034": "San Rafael", "34900": "Napa",
                 "42220": "Santa Rosa", "46700": "Vallejo"}
        csv = "level,place_id,frequency,hpi_flavor,hpi_type,yr,period,index_nsa\n"
        for code in areas:
            csv += f"MSA,{code},quarterly,all-transactions,traditional,2025,1,110\n"
            csv += f"MSA,{code},quarterly,purchase-only,traditional,2025,2,999\n"
        with patch.object(housing, "fetch", return_value=csv):
            result = housing.prices()
        self.assertEqual(result["labels"], ["2025 Q1"])
        self.assertEqual(result["series"], {n+" metro": [110.] for n in areas.values()})


if __name__ == "__main__":
    unittest.main()
