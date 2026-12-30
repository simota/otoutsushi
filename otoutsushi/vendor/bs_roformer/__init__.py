"""BS-RoFormer, as published in ZFTurbo/Music-Source-Separation-Training (MIT).

bs_roformer.py is commit e491b540cac3a91ba0d438984adab3cdcaf527e6 and attend.py commit
733d21684b83c0f9328517cf3ffe63d8188f0db4 of models/bs_roformer/, themselves based on
lucidrains/BS-RoFormer (MIT). Changes: beartype's runtime type checks are removed and
Attend is imported relatively. See THIRD_PARTY_NOTICES.md.
"""

from .bs_roformer import BSRoformer

__all__ = ["BSRoformer"]
