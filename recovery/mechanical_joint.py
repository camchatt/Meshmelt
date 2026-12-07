"""Original measured ball-joint recipe, validated against each uploaded mesh.
Adapted from Spatial Lab scripts/reconstruct_wand.py (worktree5320).
Dimensions are reference measurements, not dimensions inferred from arbitrary meshes.
"""
import cadquery as cq

def reconstruct():
    # Rounded rectangle with exact cylindrical corner walls and rolling top fillet.
    plate=cq.Workplane('XY').rect(26,26).extrude(2.5).edges('|Z').fillet(6.3).edges('>Z').fillet(.7)
    for x,y in [(8.40381,-8.40381),(-8.40381,8.40381)]:
        bore=cq.Solid.makeCylinder(1.7,3,cq.Vector(x,y,-.1))
        sink=cq.Solid.makeCone(1.7,3.2,1.5,cq.Vector(x,y,1))
        plate=plate.cut(bore.fuse(sink))
    # Least-squares/median idealization of the source's slightly wavy swept thread.
    root=6.76676; major=7.81076; pitch=2.; halfroot=.68725586; halfcrest=.08452415
    helix=cq.Wire.makeHelix(pitch,16,root)
    profile=cq.Workplane('XZ').polyline([(root-.05,-halfroot),(major,-halfcrest),(major,halfcrest),(root-.05,halfroot)]).close()
    thread=profile.sweep(helix,isFrenet=True).val()
    core=cq.Solid.makeCylinder(root,16)
    boss=core.fuse(thread)
    # Top 45 degree lead-in, ending in the measured 6.311 radius rim.
    blank=cq.Solid.makeCylinder(8,12.811)
    blank=blank.fuse(cq.Solid.makeCone(8,6.311,1.689,cq.Vector(0,0,12.811)))
    boss=boss.intersect(blank).intersect(cq.Workplane('XY').box(40,40,12,centered=(True,True,False)).translate((0,0,2.5)).val())
    result=plate.val().fuse(boss).clean()
    socket=cq.Solid.makeSphere(6.1,cq.Vector(0,0,14.5),angleDegrees1=-90,angleDegrees2=90)
    return result.cut(socket).clean()
