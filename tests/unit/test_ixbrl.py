"""Unit tests for Pay Versus Performance iXBRL tag extraction."""

from decimal import Decimal

from corp_researcher.parsing import extract_pvp_ixbrl_anchors


def test_extract_pvp_ixbrl_anchors_with_scale_and_multiple_years() -> None:
    html = """
    <html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL">
      <body>
        <table>
          <tr>
            <td>
              <ix:nonFraction name="ecd:PeoTotalSummaryCompTableAmt" scale="3">
                10,595
              </ix:nonFraction>
            </td>
            <td>
              <ix:nonFraction name="ecd:NonPeoNeoAvgSummaryCompTableAmt" scale="3">
                4,210
              </ix:nonFraction>
            </td>
          </tr>
          <tr>
            <td>
              <ix:nonFraction name="ecd:PeoTotalSummaryCompTableAmt" scale="3">
                9,428
              </ix:nonFraction>
            </td>
          </tr>
        </table>
      </body>
    </html>
    """
    anchors = extract_pvp_ixbrl_anchors(html)
    assert anchors.peo_sct_total == Decimal("10595000")
    assert anchors.non_peo_neo_avg_sct_total == Decimal("4210000")


def test_extract_pvp_ixbrl_anchors_returns_none_when_absent() -> None:
    anchors = extract_pvp_ixbrl_anchors("<html><body><p>No iXBRL tags</p></body></html>")
    assert anchors.peo_sct_total is None
    assert anchors.non_peo_neo_avg_sct_total is None
