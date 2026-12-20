"""Recessed locating rim with integral snap beads and matching pockets."""
import cadquery as cq


def apply_lip_joint(lower, upper, envelope, z, locking=False, gap=0.2):
    if not 0.15 <= gap <= 0.25:
        raise ValueError('Lip clearance must be 0.15–0.25 mm')
    d = envelope['dimensions']
    segments = []
    # Local tangent coordinate follows the rotated XZ profile.
    for face, radius, angle, length, sign in [
        ('x-', d['outer_width_mm']/2, 180, d['outer_length_mm'], -1),
        ('y+', d['outer_length_mm']/2, 90, d['outer_width_mm'], -1),
        ('x+', d['outer_width_mm']/2, 0, d['outer_length_mm'], 1),
        ('y-', d['outer_length_mm']/2, -90, d['outer_width_mm'], 1)]:
        intervals = [(-length/2+3, length/2-3)]
        for p in envelope['cutouts']:
            if p['face'] != face:
                continue
            a,b = sorted((sign*p['u_min'],sign*p['u_max']))
            a-=3; b+=3  # protect later port enlargement
            intervals = [(l,r) for lo,hi in intervals for l,r in
                         [(lo,min(hi,a)),(max(lo,b),hi)] if r-l>=5]
        def prism(points, width, offset):
            return (cq.Workplane('XZ').polyline(points).close().extrude(width/2,both=True)
                    .translate((radius,offset,z)).rotate((0,0,0),(0,0,1),angle))
        for lo,hi in intervals:
            span=hi-lo; center=(lo+hi)/2
            # 0.65 mm locating rim, 2.4 mm tall, tapered entry.
            lip=prism([(-2,-.4),(-1.35,-.4),(-1.35,2.1),(-1.6,2.4),(-2,2.4)],span,center)
            recess=prism([(-2.1,-.01),(-1.35+gap,-.01),(-1.35+gap,2.4+gap),(-2.1,2.4+gap)],span+2*gap,center)
            lower=lower.union(lip); upper=upper.cut(recess)
            offsets=[]
            if locking:
                # Four corner-adjacent detents; no external cantilever hooks.
                targets={'x-':[length/2-8], 'y+':[-length/2+8,length/2-8], 'y-':[length/2-8], 'x+':[]}[face]
                for u in targets:
                    if lo+3<=u<=hi-3:
                        # Lead-in ramp at top; steeper retaining shoulder below.
                        bead=prism([(-1.45,.65),(-.95,.85),(-.95,1.1),(-1.45,1.95)],5,u)
                        pocket=prism([(-1.45,.5),(-.85,.5),(-.85,1.2),(-1.45,2.05)],5+2*gap,u)
                        lower=lower.union(bead); upper=upper.cut(pocket)
                        offsets.append(u)
            segments.append(dict(face=face,length_mm=span,local_center_mm=center,height_mm=2.4,lip_thickness_mm=.65,clearance_mm=gap,detents=len(offsets),detent_offsets_mm=offsets,nominal_radial_engagement_mm=round(.4-gap,3) if offsets else 0))
    if locking and sum(s['detents'] for s in segments)!=4:
        raise ValueError('Four corner detents could not be placed safely')
    return lower,upper,segments
