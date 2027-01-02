"""Integration test. Writes synthetic records only. Use an isolated demo database."""
import os
import uuid
from playwright.sync_api import sync_playwright

base = "http://localhost:3001"
amber = "04100000-0000-4000-8000-000000000001"
indigo = "04100000-0000-4000-8000-000000000002"
password = os.environ["DEMO_SEED_PASSWORD"]
tag = uuid.uuid4().hex[:8]

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=os.getenv("CHROME_PATH"))
    page = browser.new_page()
    page.set_default_timeout(9000)
    page.on("pageerror", lambda error: print("Page error", error))
    page.goto(base)
    page.get_by_label("Email").fill("demo.superadmin@example.com")
    page.get_by_label("Password").fill(password)
    page.get_by_role("button",name="Sign in →").click()
    page.get_by_text("Platform administrator").wait_for()
    page.get_by_label("Society",exact=True).select_option(amber)
    page.get_by_role("link",name="Ownerships").click()
    page.locator("tbody tr").first.wait_for()
    assert "Demo Block" in page.locator("tbody").inner_text()
    page.set_viewport_size({"width":390,"height":844})
    page.get_by_label("Society",exact=True).select_option(indigo)
    page.locator("tbody tr").first.wait_for()
    assert "Indigo" in page.locator("tbody").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    print("Browser: sign in, ownership names, switch and mobile width passed")
    def call(endpoint,expected=200,**body):
        response=page.request.post(base+"/api/backend/"+endpoint,headers={"Origin":base,"X-Portal":"1","Content-Type":"application/json"},data=body)
        print(endpoint,response.status)
        assert response.status==expected,(endpoint,response.text()[:200])
        return response.json()
    def login(user,code=200):
        return call("login",code,email="demo."+user+"@example.com",password=password)
    def write(action,**fields):
        return call(action,society=amber,fields=fields)
    def rows(key):
        return call(key,society=amber)["items"]
    assert page.request.post(base+"/api/backend/me",headers={"Origin":"https://unrelated.invalid","X-Portal":"1","Content-Type":"application/json"},data={}).status==403
    page.get_by_role("link",name="Buildings",exact=True).click()
    page.get_by_role("button",name="Add building",exact=True).click()
    page.locator('dialog input[name="name"]').fill("Browser "+tag)
    page.locator('dialog input[name="total_floors"]').fill("2")
    page.get_by_role("button",name="Confirm add building").click()
    page.get_by_text("Browser "+tag,exact=True).wait_for()
    page.get_by_role("link",name="Audit history").click()
    page.locator("tbody tr").first.wait_for()
    print("Browser: mobile building and audit screen passed")
    call("createSociety",fields={"name":"Test "+tag,"registration_no":tag})
    new=next(s for s in call("societies",query=tag)["items"] if s["name"]=="Test "+tag)["society_id"]
    call("editSociety",record=new,fields={"name":"Estate "+tag})
    for op in ["suspend","activate"]:
        call(op,record=new)
    uid=call("account",fields=dict(first_name="Local",last_name="Test",email=tag+"@example.com",initial_password=password))["user_id"]
    mid=call("assign",fields=dict(user_id=uid,assignment=new))["membership_id"]
    call("grant",fields=dict(membership_id=mid))
    assert call("administrators")["pending"]
    call("changeAdmin",record=mid,user=uid,fields=dict(email=tag+"@example.com",is_active="true",first_name="Edited"))
    for state in ["INACTIVE","ACTIVE"]:
        call("membership",record=mid,fields={"status":state})
    call("revoke",record=mid)
    call("logout")
    call("me",401)
    login("amber.owner",403)
    login("amber.guard",403)
    assert len(login("dual")["choices"])==1
    call("units",403,society=indigo)
    call("logout")
    login("amber.admin")
    call("societies",403)
    call("createSociety",403,fields={"name":"Denied"})
    call("residents",403,society=indigo)
    write("building",name="Test "+tag,total_floors="2")
    b=next(r["building_id"] for r in rows("buildings") if r["name"]=="Test "+tag)
    f=call("floors",society=amber,record=b)["items"][0]["floor_id"]
    write("unit",building_id=b,floor_id=f,unit_number=tag)
    u=next(r["unit_id"] for r in rows("units") if r["unit_number"]==tag)
    write("type",name="Studio "+tag)
    t=next(r["unit_type_id"] for r in rows("types") if r["name"]=="Studio "+tag)
    call("unitType",society=amber,record=u,fields={"unit_type_id":t})
    write("resident",first_name="Local",last_name=tag,unit_id=u,resident_type="OWNER",move_in_date="2025-01-01")
    people=rows("residents")
    p=next(r["person_id"] for r in people if r["unit_id"]==u)
    tenant=next(r["person_id"] for r in people if r["resident_type"]=="TENANT")
    write("vehicle",registration_number="DEMO"+tag,vehicle_type="CAR",unit_id=u,person_id=p)
    v=next(r for r in rows("vehicles") if r["unit_id"]==u)
    call("updateVehicle",society=amber,record=v["vehicle_id"],fields=dict(registration_number=v["registration_number"],vehicle_type="CAR",colour="Blue",person_id=p,unit_id=u))
    call("deactivate",society=amber,record=v["vehicle_id"])
    write("ownership",unit_id=u,person_id=p,share_percentage="100",start_date="2025-01-01")
    write("lease",unit_id=u,owner_person_id=p,tenant_person_id=tenant,lease_start="2025-02-01")
    call("updateOwner",society=amber,record=next(r["ownership_id"] for r in rows("ownerships") if r["unit_id"]==u),fields={"ownership_type":"SOLE","share_percentage":"100"})
    call("editLease",society=amber,record=next(r["lease_id"] for r in rows("leases") if r["unit_id"]==u),fields={"owner_person_id":p})
    call("moveIn",society=amber,fields=dict(unit_id=u,person_id=p,occupancy_type="OWNER",move_in_date="2025-02-01"),expected=409)
    for key,op,pk,fields in [("leases","endLease","lease_id",{"lease_end":"2025-04-01"}),("occupancies","moveOut","occupancy_id",{"move_out_date":"2025-03-01"}),("ownerships","transfer","ownership_id",{"receiving_person_id":tenant,"transfer_date":"2025-06-01"})]:
        row=next(r for r in rows(key) if r["unit_id"]==u)
        call(op,society=amber,record=row[pk],fields=fields)
    write("moveIn",unit_id=u,person_id=p,occupancy_type="OWNER",move_in_date="2025-04-01")
    assert any(r["action"]=="building_created" and r["entity_id"]==b for r in call("audit",society=amber,query="building_created")["items"])
    assert "items" in call("operations",society=amber,op="queue",fields={"page":0})
    call("logout")
    browser.close()
