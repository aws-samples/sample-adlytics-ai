# SPDX-License-Identifier: MIT-0
"""The declared revision of the deep-input code, carried in every deep cache key.

ADR-076 decision 1 (2026-10-05 amendment, design R5-5): deep enrichment runs only on a cache
miss, so the enriched input cannot be digested into the key it is looked up by. Each entry
pairs a revision name with the digest of the deep-input code's in-repository import closure
plus the metric dictionary (``tests/unit/test_deep_input_revision.py`` computes it). The test
fails until a new entry is appended after any change there, so a deep-input change always
moves every deep key. Append only: never edit or remove an entry. Revisions that never
deployed are harmless.
"""

from __future__ import annotations

from typing import Final

DEEP_INPUT_REVISIONS: Final[tuple[tuple[str, str], ...]] = (
    ("2026-10-05.1", "2a30c912d6742dc6a7180be244f44c9f64a1bca94671f9d3875e3d7df5edf466"),
    ("2026-10-05.2", "0c211fd74d9d5ac168ad2ceab69971b5e1af4c7087ead6db45245265a89a29f3"),
    ("2026-10-07.1", "4f228438d39f85a968656fab952ba1baa3f588fc6f5495721104c05e5c36bd78"),
    ("2026-10-07.2", "3a0fca7539e938911169bb5ef9b798cf1f995f4c8e2aa630c12f6bff3b6fb503"),
    ("2026-10-07.3", "acec9afbe8f53a7aa9067bdc3facaf9dfde8ddb0a75a16c76d5e355687ae9f2b"),
    ("2026-10-07.4", "9f90a94c71dbde64d0ad0678846a12f229498ab102240f0b54f20afa35d08fe0"),
    ("2026-10-07.5", "5f8766db4e2366be090198c820e2bbb7bd041c6c3c29a3983a93f62d042873e6"),
    ("2026-10-07.6", "2475738fb7a6605604374b7989516711d9a4b4350cb3110298bb4025f8821ed0"),
    ("2026-10-07.7", "1a6dfd7efec1fda377c684907bb589affc09fde03d50de435f5e3af5fab4c496"),
    ("2026-10-07.8", "be662222be277d4bf1cc44a437a002373b1d4ec5c15a52fd5fa35064e8f7c298"),
    ("2026-10-07.9", "ba9232c729c8701a351d25fecb49e7a4c63b48f83f9d4cd61a210c96c948c409"),
    ("2026-10-08.1", "824cec4a8c0f1d0d177d72627086cbfd640e786eece8c90fcfaa9c6f3caf8b8d"),
    ("2026-10-08.2", "430ba5f71ae601da567faca6020fb88a9f0418c0835a11d8e8a73ffd5162acc9"),
    ("2026-10-08.3", "a16ed252a797541b1157a8c44e7ca87e82e0a8305302e2bd2441e91411d57ed5"),
    ("2026-10-08.4", "117efec00d0b13b44561051f8888f43aa879298449144b2d6265303da79b096a"),
    ("2026-10-08.5", "ea7bd86a742934b07b6ee5b8de2a15d81f403a8385ae32ae3a19b6b80fa4eb9b"),
    ("2026-10-08.6", "ef0f042b41afb953c9ff3685afb900f9596ead9c6a5afcba2a6edd32243a08cd"),
    ("2026-10-08.7", "ffd8d7987b389e1aa93a05d6842f66a1b3922d566bae5eb9b2c9a91a76be9977"),
    ("2026-10-08.8", "69655bb97c169c37625932f8066cd94c4bb6d2fd0a4782486ce295a49e965015"),
    # 2026-10-09.1 to .8 are feat/bo-wave2's 2026-10-08.1 to .7 and 2026-10-09.1, renumbered
    # past feat/ui-ia-impl at the integration merge; .9 is the merged closure.
    ("2026-10-09.1", "c6b3bc6f5afd3bf9486e1e73ae7501885041a35f999037c96b7bad932fbfe427"),
    ("2026-10-09.2", "b51cab6ae5414f10e5a336aa3d0e3c3b259c40fba84fba88795a1f62531d9383"),
    ("2026-10-09.3", "3d8452f5fec8a33996447969f5b59e7703383d6646966b93e1e7434fd6395bf7"),
    ("2026-10-09.4", "79ad29cedbc411c2946fd6ec657e25c08717b39bde9f6a7ebcfddb3c9ca2089d"),
    ("2026-10-09.5", "203a49be3aa92fa605c345f802f2b8bd405392a9c32a44ae5c20d75d10fdc691"),
    ("2026-10-09.6", "80919b86d34b22266d7be5913a34b7cb24ea97a67acabf1312db1eb05b32cc4a"),
    ("2026-10-09.7", "5559d401af0ead760e7c219da0e39f922a4470ae5baabb547f78195860cca49a"),
    ("2026-10-09.8", "342b3193ddc8ab4ea61ee8553f6c450e565f6778cad93093f5ffbb69e32c914f"),
    ("2026-10-09.9", "fa644c9e1b727a4d2c1beef152547f6055a236d806da4c79d10aee9621d2051f"),
    ("2026-10-09.9.1", "f3d7940ba9ef8fc62b8e906695798a9ba36fb2ab08bb2d67cfe6e404ccffd337"),
    ("2026-10-09.9.2", "b657da6b5728fd013693567672c698b313c4272232cea6c765506807156afccb"),
    ("2026-10-09.9.3", "e2321d50236a416f5b6431b035b420e14c99b1af8b6b6f09b249393cd24bc174"),
    # The feat/insight-data-ux-refresh S6 part 2 merge closure. That branch's own 2026-10-09.1
    # to .7 (graph seam re-exports and error codes, slices 3 to 5ii) never deployed and collided
    # with the names above, so they are folded into this one entry.
    ("2026-10-09.9.4", "6cf3768c0b78862fddbc3874f10aa1e472aef657b6f1e0e35cedacdb54584e88"),
    # S6 part 2 slice 7 (1b): the GRAPH_UNIT error codes in domain.shared_kernel.errors.
    ("2026-10-10.1", "671efe944275ed30c7b99438261432960dd4f3fe162dc48df4a6b8df83a17c8f"),
    # Slice 7 (1b, D37): the batch span constant in the generated spans and tracing re-export.
    ("2026-10-10.2", "fef32ff68f3950502a32a42e395c7b757027c2fbc08f0c8a8b90dfbfbf6bbe0c"),
    # The feat/hardening-no-silent-failure merge closure. That branch's own 2026-10-09.9.4,
    # 2026-10-09.9.5 and 2026-10-11.1 (reported closure errors and the ruff format) never
    # deployed and its 2026-10-09.9.4 collided with the name above, so they fold into this one.
    ("2026-10-11.2", "5206eeca8faf3fa29742b7407cde6d5310bb12daf9218646a904cd58b50f52e5"),
    # The S6 part 2 slice 5s merge closure. feat/insight-data-ux-refresh's own 2026-10-11.1 (the
    # D7 placeholder error codes retired in domain.shared_kernel.errors) never deployed and
    # collided with the hardening name folded above, so it folds into this one.
    ("2026-10-11.3", "bc95727fdf2df19e5e1faf954738c648befffa15148aa59c9ea9d5e48b5a1c84"),
    # feat/graph-bake-delivery: the V3 bake spans in the generated spans and tracing re-export,
    # the per-window preset-artifact plan counts and sibling pairs, and the precompute insight
    # handler's model-concurrency telemetry.
    ("2026-10-13.1", "c310ce79caa3fb4cedfa4548f8327365559719e86c361783da402c3a5e388de5"),
    # feat/graph-bake-delivery FEAT-003 and its closure: the cohort-correlation span context,
    # the conditional athena.query correlation, and the promoter pass/domain span constants.
    ("2026-10-15.1", "b7c4c69029a6d2dd765860d32f0ff59b96d88bfe25d66763e48252d928b17382"),
    # The D2 integration merge closure (feat/ui-ia-impl 041e0235 and feat/reach-presentation
    # e36cd38f into feat/graph-bake-delivery). That branch's own 2026-10-10.1 to 2026-10-13.9.2
    # never deployed and collided with the names above, so they fold into this one entry.
    ("2026-10-15.2", "d54ae0429e0056b2e884f0ee98d5220563523259823a5ef2312369e6e865ea6a"),
    # D2 spike S0's horizon-bounded whole-scope reads (plan A5.1 I9): the entity catalog and
    # segment labels read the newest publication only, and the CURRENT port takes a horizon.
    ("2026-10-15.3", "b5ecfb125628bf1f549790c7dee3e0ea1fa3735a83ef42f29ea887a24db2eeb2"),
    # ADR-139: the page absence catalog, the grant-serving refusal count and the one serving
    # predicate enter the handler's closure.
    ("2026-10-16.1", "e942bfb0fe109530603360d93c7888f88df8006134bea31b9d9712e1436c00ce"),
    # D2 chat seams: typed filter binds and no fold over an unstored suppression flag
    # (379098fe, deployed without its entry), a no-period request on a periodic metric at the
    # latest measured period, and the governed "last quarter" reference period.
    ("2026-10-17.1", "8b99866553399a2a29efce8912783f1e4b605b22de9c39d0dce8c5650dfbad55"),
    # D2 chat answers: an exact `requires` selector pinned as a governed default, the response's
    # non-additivity marker with no total across an exact-only axis, and the NTB synonyms.
    ("2026-10-17.2", "ea0520e6d022abc278228eadb51817079842c6a4d8c2443de057ba0bac1b7911"),
    # Review r1 of 2026-10-17.2: the marker on compared rows, grain-name wording, and no pin on a
    # `requires` key that is also one of the metric's grains.
    ("2026-10-17.3", "c786df1253098343a4031a622522cf81c3bfe57e57b0c25c8be6783f4d792e6f"),
    # Review r2 of 2026-10-17.3: the comparison answer's additivity inputs are required.
    ("2026-10-17.4", "3ee4bbbf88fbce1421eeadb9731ebd412588438707f4d73036b2fba3ae200655"),
    # The D2 phase 2 merge closure: fix/graph-noeligible-settle (with fix/serving-resilience,
    # whose 2026-10-16.1 sits above in name order) into feat/d2-integration.
    ("2026-10-17.5", "dc56ea7562d74a67f1c9f2fd64de069398003cc06a89149738d5beb8db8ac524"),
    # campaign-detail-500: portfolio deep inputs read only the focus metrics a sibling declares,
    # and a campaign's delivery requests DSP media quality only for an Amazon DSP selection.
    ("2026-10-18.1", "dcd53f68a5c4f487bc0dabe2143282ce3667177612b003be9f09276981e10ee5"),
    # campaign-detail-500 review 3: the media-pin refusal's context keys join the declared
    # error-context vocabulary in telemetry reporting.
    ("2026-10-18.2", "1b7e0f9421fc6138ee794b7de115e4598a761740f1e79e05d7dfbf27dac48f9c"),
    # dsp-cpc-derive: CPC derived from accepted spend and clicks, not a planned quotient.
    ("2026-10-19.1", "c3316551d07ffb2cb480e4b48a54e1319fc92860a275aced749af9c961dcc63c"),
    # ui-refresh 1.1: resolve_temporal gives a calendar default no day-count default window.
    ("2026-10-22.1", "371b804b7a9c3821226d37e353c53fc5b8c47edf02c486b5ac19821a17d8a4a1"),
    # ui-refresh 2.1 (ADR-151): no page entry owns `/`. Named .3 because the Tier 1 integration
    # tree deployed its merge closure to dev as 2026-10-22.2.
    ("2026-10-22.3", "4af6dfa54bb3d1c68024986fbbe60383998b551af9e4d0ed4703c7c0ef63bec7"),
    # ui-refresh 3.8: an optional customer question on a page's navigation block. Named .5
    # because the Tier 2 integration tree deployed its merge closure to dev as 2026-10-22.4.
    ("2026-10-22.5", "2bf390bc02ee31a1bf09bce266bd3e7a618d4d487f705a2e74e5ea5d108174ee"),
    # Scale limits b1 and b2 replayed onto public main 04d7877c: statement waits and
    # throttled-start retries (ADR-144), bake row ceilings, transports and folds (ADR-143), the
    # isolated-refusal table (ADR-142) and streamed writes with the sharded sibling index
    # (ADR-145). That branch's own 2026-10-21.1, 2026-10-22.1 and 2026-10-22.2 never deployed and
    # collided with the names above, so they fold into this one entry.
    ("2026-10-23.1", "5cfa98be72392bd3bc65c0cc5dc4e8885639ee568adf5385c7943d1517620b77"),
    # Scale limits r2a (ADR-141, ADR-152): Audiences v2 serves every DSP campaign as paged parts
    # and its over-bound page-level body is deleted.
    ("2026-10-25.1", "d015211205cdef0298a73db06e5bd0d67a91c4cf76cc2c785e1b15bbeb4d6dd0"),
    # Scale limits r2b (ADR-152): the Campaigns bake folds its compares into one compact record
    # per campaign and writes its name roster as shards.
    ("2026-10-25.2", "71a029022ddf25f96537cbd7c5d983ffa9a6264dfc4ea9c9d05991ab51731dcc"),
    # Perf follow-up A1 (render format 14): each Campaigns body carries its highest and lowest
    # return lists, and a format-13 body is the page's absence, never decoded.
    ("2026-10-26.1", "33271938e610d48bf844f4fec09e0e8d5a9f8cc92fe9f0793317b3e2d72b98ec"),
    # Perf follow-up B: Campaigns segments order each population once per ordering; bytes
    # unchanged. Named .5 because perf branches and dev integration trees hold .1 to .4.
    ("2026-10-27.5", "48c99611044ae764b3717d0bb2579d26ee8f56dca98145892257a8402dfc4a9f"),
    # Perf hygiene F4: the closure's YAML parsing goes through adapters.outbound.repository_yaml
    # (libyaml's C loader). Parsed values are unchanged; the closure bytes moved. Named .27.7
    # because 2026-10-27.1 to .6 already name other closures on dev integration trees.
    ("2026-10-27.7", "32c5e8a4721092789fe0ffc4775761f66c54ffea89efecf9b6ab9362cd3164ed"),
    # Perf follow-up A2 (Retail health render format 12): the bake writes one Products and ads
    # part beside the product-detail children, and the parent serves it on request. Named past
    # stream C's unmerged 2026-10-27.1 to .7.
    ("2026-10-27.8", "7e9baa89570ad38f291021a7ef0fbc9d7e78fae200a405e9ca4e97c1ce2fab6e"),
    # feat/perf-products-ads-summary rebased onto public main ef80b3df: A2's 2026-10-27.8 over
    # perf hygiene F4's 2026-10-27.7. Named .28.2 because 2026-10-27.1 to .9 and 2026-10-28.1
    # name closures on other branches and dev integration trees.
    ("2026-10-28.2", "69f23a462faf86586a669466d5a5cea370a06f47fe5dc6de209e1fbe4f07b1ee"),
    # feat/perf-campaigns-sort-once rebased onto public main ef80b3df: perf follow-up B's
    # 2026-10-27.5 over A1's 2026-10-26.1 and perf hygiene F4's 2026-10-27.7. Named .28.3
    # because 2026-10-27.1 to .9, 2026-10-28.1 and 2026-10-28.2 name other closures.
    ("2026-10-28.3", "3209684462cacfbab124ce8fce7e2ea91039de0e76fdfceb8f06b5a96e710b18"),
    # feat/perf-campaigns-sort-once rebased onto public main ea39cf4a: its 2026-10-28.3 over
    # A2's 2026-10-28.2. Named .28.4 because 2026-10-28.1 to .3 name other closures.
    ("2026-10-28.4", "addda0e7bcdbbf79cfadcafa1f8b445037c969e11bea2f5e3d6e3ace78b06c64"),
    # Demand forecast slice 1: publication_selection gains ForecastHistorySelector and the
    # product hierarchy reader an optional marketplace filter; existing reads are unchanged.
    # Named .11.6 because 2026-11-11.1 to .5 may name closures on other dev integration trees.
    ("2026-11-11.6", "b701d473c7822bc2af1631f3ae0a96006495f1321c1fd187c92bbb48ed15c9eb"),
    # Demand forecast slice 1, Retail health render format 13: the trend and spark are daily
    # series (units, period and grain once) and a format-12 body is the preset's absence. Named
    # .15.4 because 2026-11-15.1 to .3 may name closures on other dev integration trees.
    ("2026-11-15.4", "1354d6112de6cf449627d58253443a31639c7e6733bb1a56ae0d201873fab868"),
    # Demand forecast slice 2: the dictionary gains its operational_metrics section, which
    # load_catalog() validates and never returns; deep inputs are unchanged.
    ("2026-11-16.1", "c87b52dab06ec78b647fc7f6daa09bb32a9f86e8dac14200494c53e2c831b27e"),
    # Demand forecast slice 2 (A7): the generated spans and the tracing re-export gain the
    # DEMAND_FORECAST_PUBLISH span; deep inputs are unchanged.
    ("2026-11-16.2", "e0aa8e36ac9ba4cef4a307807b683ad21e6c95e8431580ebf63364b278d7cae5"),
    # Demand forecast slice 3 (ADR-163): the generated spans and the tracing re-export gain the
    # DEMAND_FORECAST_READ span, and QualifierKind gains FORECAST; deep inputs are unchanged.
    ("2026-11-17.1", "0afcff5a52980fa57c35e375fa0bcd38aa597785a123e81d155540545e1ee2b2"),
    # Demand forecast slice 3 (ADR-163): the generated spans and the tracing re-export gain the
    # FORECAST_GATEWAY span with its tool entry point; deep inputs are unchanged. Deploys with
    # 2026-11-17.1, so deep insights regenerate once.
    ("2026-11-17.2", "754ae339f9af6c1463f4bc79ac10b8f4a3e27267c9ba558dbbe127c26e50b0be"),
    # Demand forecast slice 3 (OQ-29): MAX_ARTIFACT_BYTES rises to the served bound and the
    # bake cap gains its derivation; deep inputs are unchanged. Deploys with 2026-11-17.1 and
    # .2, so deep insights regenerate once.
    ("2026-11-17.3", "6953230c482b6931442c4131a101fedf0fe725f612aa65d873488c134f679203"),
    # Saturation v1 slice 2 (ADR-164): QualifierKind gains the five spend-response qualifiers;
    # deep inputs are unchanged. Named .12-03.2 because .1 may name a dev integration closure.
    ("2026-12-03.2", "fdf462144a57e450d8f222b9279423d5043c1f91f7e0c99f345b74240dbdf747"),
    # Saturation v1 slice 4a (ADR-164, Campaigns render format 15): each Campaigns body carries
    # its filter's spend response block; deep inputs are unchanged.
    ("2026-12-03.3", "211c0741059a6ad9f73aee4f4c9342f148d6c8f97b5255da26b0796968b95b29"),
    # Saturation v1 slices 5, 5b, 6 and 4b (ADR-164): the metric dictionary gains the `modelled`
    # section, the catalog its modelled metric, and the spend-response domain and the slotted
    # fold enter the closure. Deploys with 2026-12-03.2 and .3, so deep insights regenerate once.
    ("2026-12-03.4", "7783d5b755a5fdfe47ff6a019ed7dd758ad9f2d75acbc3b522eff92fdec37191"),
    # Saturation v1 (ADR-164): the policy gains the two ROAS captions, observed and modelled;
    # deep inputs are unchanged. Deploys with 2026-12-03.2 to .4.
    ("2026-12-04.1", "7981cb853ec0ed04995c5d5b047cbdff5666694197ff8be15f4de45f689b2dfa"),
    # Saturation v1 final review (ADR-164, Q2): QualifierKind gains SEPARATE_LINES, so a move's
    # "lines aren't added" is mandatory; deep inputs are unchanged. Deploys with 2026-12-03.2 to
    # 2026-12-04.1.
    ("2026-12-04.2", "a7b9c9d68abbf747a137db1fa0c3fa75759ff25970d13653a5f204639edafd51"),
    # Saturation v1 final review pass 2 (ADR-164, F1): a curve shard count leaves no shard empty;
    # deep inputs are unchanged. Deploys with 2026-12-03.2 to 2026-12-04.2.
    ("2026-12-04.3", "bc8905d84e3cba4514b0825677e2b3b1f28ee266df1c7f5a0d9e6bfbd20aabcf"),
    # Retail health render format 14: the body states its page-wide freshness qualifiers once
    # and the decoder expands them back into each row; deep inputs are unchanged.
    ("2026-12-08.1", "f7f45368e60cf9b4514abb400aeff9f80b6d26ca4a63935f669fea009a11e10e"),
    # Data Kiosk forecast (ADR-165): MeasurementBasis gains AMAZON_FORECAST and the catalog its
    # served facts; deep inputs are unchanged.
    ("2026-12-09.1", "db2780b9bf6e20547890407e45e4b4502d7e4b6b7605f30e2ccf94f07efcdca4"),
    # Data Kiosk forecast (ADR-165): the span contract gains AMAZON_FORECAST_PUBLISH; deep
    # inputs are unchanged. Deploys with 2026-12-09.1.
    ("2026-12-09.2", "25a7131f49908d4af9bec0d31eda7218e36a735ce9264020733b00c924464392"),
    # Data Kiosk forecast (ADR-165): QualifierKind gains STREAM, ACCURACY_NOT_MEASURED, ESTIMATE
    # and BAND_SUM, and the dictionary its served facts; deep inputs are unchanged. Deploys with
    # 2026-12-09.1 and .2.
    ("2026-12-09.3", "d62b40e64d6c53e291ad52956a24a5b9ef87722e6f6fb9a0f60a8ee5175a00d8"),
    # Data Kiosk forecast (ADR-165): QualifierKind gains BACKORDER for a negative on-hand; deep
    # inputs are unchanged. Deploys with 2026-12-09.1 to .3.
    ("2026-12-09.4", "e173386138da6fbe8cb2c8fee2fb72b341590f12fec0391f4c1d1af50a3442df"),
)
DEEP_INPUT_REVISION: Final[str] = DEEP_INPUT_REVISIONS[-1][0]
"""The revision every deep cache key carries (``#DEEPINPUT#<revision>``)."""
