for h in ['left','right']:
 q=read('study/bottle/contact_summary.json')['hand_displacements'][h]['vs_observed_mesh']
 bake_extra['bottle_'+h+'_p95_glove_change_m']=q['p95_mm']*.001
 bake_extra['bottle_'+h+'_peak_glove_change_m']=q['p100_mm']*.001
 q=read('study/bread/clean_audit.json')['hand_'+str(int(h=='right'))]
 bake_extra['bread_'+h+'_p95_control_change_m']=q['p95_vertex_shift_mm']*.001
 bake_extra['bread_'+h+'_peak_control_change_m']=q['max_shift_mm']*.001
wc=read('study/bottle/contact_summary.json')['water']
bake_extra['water_final_volume_range_m3']=[x*1.e-6 for x in wc['volume_range_ml']]
bake_extra['water_final_maximum_holdout_error_m']=wc['final_level_holdout']['max_absolute_mm']*.001
bake_extra['bread_minimum_studio_clearance_m']=read('study/bread/clean_audit.json')['measurements']['after']['min_clearance_to_table_mm']*.001
verified.add('study/cache/deformation.csv')
defm=np.loadtxt(R/'study/cache/deformation.csv',skiprows=1,delimiter=',')
assert np.array_equal(defm[:,0],np.arange(24,3894))
bake_extra.update(eggplant_forward_peak_compression_m=defm[:,4].max()*.001,eggplant_forward_peak_plane_shift_m=abs(defm[:,3]).max()*.001,eggplant_forward_peak_support_lift_m=defm[:,5].max()*.001)
bake_extra.update(eggplant_baked_frames=len(baked),eggplant_baked_guard_retried_frames=int(np.sum(baked[:,6]>0)),eggplant_baked_highest_guard_trial=int(np.max(baked[:,6])),eggplant_baked_hand_projection_frames=int(np.sum(baked[:,4]>0)),eggplant_baked_peak_hand_projection_m=np.max(baked[:,4])*.001,eggplant_baked_minimum_board_plane_gap_m=np.min(baked[:,3])*.001,eggplant_baked_peak_guard_displaced_volume_per_frame_m3=np.max(baked[:,5])*1.e-6,eggplant_baked_surface_intersection_frames=int(np.sum(np.any(baked[:,7:]>0,axis=1))))
