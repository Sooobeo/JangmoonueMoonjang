"""Independently verify the four natural-cohort input sets without reading test outcomes."""
import hashlib
import json
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
NAT=HERE.parent/"natural"
read=lambda p:json.loads(p.read_text("utf-8"))
def compact(t):return "".join(t.split())
def fingerprint(p):
    return hashlib.sha256(json.dumps(p,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def audit(filename):
    path=NAT/"agreement"/filename;d=read(path)
    assert len(d["tasks"])==24 and len(d["materials"])==4
    checked=[]
    for item,role_material in d["materials"].items():
        rc=item.split("-")[0];issuer=NAT/"issuers"/rc
        authorized=read(issuer/"a0.json")
        a0=authorized["original_physical_pages"]
        item_pages=next(row["pages"] for row in authorized["items"] if row["item_id"]==item)
        c=read(issuer/"c_private.json")["sources"]
        for role,mat in role_material.items():
            ori=mat["original"];fmt=mat["format"];directional=mat["directional"]
            idx={f["id"]:f for f in ori["evidence"]}
            meta=d["sources"][item+"/"+role]
            assert set(idx)=={f["id"] for f in meta}
            for f in meta:
                if role=="A0":assert f["locator"] in item_pages,(item,f["locator"],item_pages)
                src=a0[str(f["locator"])] if role=="A0" else c[f["locator"]]["masked_excerpt"]
                assert compact(idx[f["id"]]["text"]) in compact(src)
                assert hashlib.sha256(src.encode()).hexdigest()==f["source_sha256"]
            piv={f["id"] for f in meta if f["pivotal"]}
            assert ori["evidence"]==list(reversed(fmt["evidence"]))
            assert [f for f in ori["evidence"] if f["id"] not in piv]==directional["evidence"]
            assert all({k:v for k,v in ori.items() if k!="evidence"}==
                       {k:v for k,v in other.items() if k!="evidence"} for other in (fmt,directional))
            if role=="C":
                text=json.dumps(mat,ensure_ascii=False)
                assert all(n not in text for n in ["마더스제약","이나인페이","삼진제약","경동제약","명인제약","공모가","접수번호","rcpNo","심사결과","최종선정"])
            for form,packet in mat.items():
                task=next(t for t in d["tasks"] if (t["item"],t["role"],t["form"])==(item,role,form))
                assert fingerprint(packet)==task["payload_hash"]
            checked.append({"item":item,"role":role,"pivots":sorted(piv),"forms_count":3,"source_count":len(meta)})
    drug=d["materials"]["20261110000330-13"]["C"]
    assert "생산설비를 통해" in "".join(f["text"] for f in drug["original"]["evidence"])
    assert "생산설비" not in "".join(f["text"] for f in drug["directional"]["evidence"])
    vals={"filename":filename,"frozen_input_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"checked":checked,
          "wire_payload_hashes_verified":24,"source_and_format_direction_passed":True,
          "renewed_direct_production_quote_verified":True,
          "outcome_blinding":"기존 역할의 네 선정 행, 최초 자료, 시험 전 파일만 읽음. 변형 응답, 채점, 순위 미열람."}
    (HERE/"자연합의_24입력_독립검산.json").write_text(json.dumps(vals,ensure_ascii=False,indent=2)+"\n","utf-8")
    print(vals["frozen_input_sha256"],len(checked))


if __name__=="__main__":audit(sys.argv[1])
