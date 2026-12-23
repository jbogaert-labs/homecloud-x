# Image search test set (beeld-model CI job)

The 120 photos that the `beeld-model` CI job uses for its image search quality gate (BZ4).
They are stored here, in a tag outside the `main` branch, so that CI never has to download them
from Wikimedia Commons (re-rendered thumbnails and renamed files made the job fail) and so that
clones of `main` stay small. `api/tests/analyse/sets/beeld.tsv` on `main` lists the size and
sha256 of every file; `api/tests/analyse/sets/beeld_fotos.ref` pins this tag to one commit.

Each file is the 1280 px wide thumbnail that Wikimedia Commons serves for the original.
Every photo is CC0 or in the public domain; the source page of each one is listed below.

| File | Licence | Source |
| --- | --- | --- |
| auto+sneeuw.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Uusikatu_47_Oulu_20180208.jpg |
| hond+strand.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Labrador-toby.JPG |
| boot+zonsondergang.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Mazandaran_Province_04.jpg |
| berg+sneeuw.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%D8%B4%DB%8C%D8%B1%D8%A8%D8%A7%D8%AF.jpg |
| kat+sneeuw.jpg | Public domain | https://commons.wikimedia.org/wiki/File:Bruno_Liljefors_-_R%C3%A4v_som_%C3%B6verraskar_en_katt_1881.jpg |
| bos+berg.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Panoramic_view_of_Sarni_Thermal_Power_Plant_from_Mathardev_Hills,_Sarni.jpg |
| strand-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Parasols,_Evening,_Beach,_Rincon_de_la_Victoria,_Andalusia,_Spain.jpg |
| strand-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Komos_site_baie_Cr%C3%A8te.jpg |
| strand-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%E6%81%A9%E7%B4%8D%E6%9D%91%E7%AB%8B%E4%BB%B2%E6%B3%8A%E5%B0%8F%E5%AD%A6%E6%A0%A1_2.jpg |
| strand-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Tommy_Beach,_on_Ishigakijima_2.jpg |
| strand-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Tommy_Beach,_on_Ishigakijima_16.jpg |
| hond-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Frauenwald,_Hundeschlittenrennen,_6.jpg |
| hond-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Changing_the_places.JPG |
| hond-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Dog_in_Chacachacare.jpg |
| hond-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Mutt_in_San_Juan_Bautista.jpg |
| kat-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Tabby_cat_with_blue_eyes-3336579.jpg |
| kat-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%D9%82%D8%B7%D8%A9_%D9%81%D9%8A_%D9%85%D8%B5%D8%B1_100.jpg |
| kat-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%D9%82%D8%B7%D8%A9_%D9%81%D9%8A_%D9%85%D8%B5%D8%B1_104.jpg |
| kat-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Chat_domestique_dormant_sur_un_banc.jpg |
| sneeuw-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:2010-01-18_Seebenalp.jpg |
| sneeuw-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Wagramer_Str-2013-02-14-IMG_1770.jpg |
| sneeuw-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Car_buried_in_snow_at_night_on_25e_Rue,_Quebec_City.jpg |
| sneeuw-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Snow-covered_25e_Rue_in_winter,_Quebec_City.jpg |
| sneeuw-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Grunewald_with_snow_2021-01-03_23.jpg |
| auto-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Avenue_Roosevelt_%C3%A0_Bruxelles,_Zen_Car_en_recharge.jpg |
| auto-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Freeway_7_(Iran)_or_the_Persian_Gulf_in_Iran_Mostafa_Meraji_2011_20.jpg |
| auto-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:One_scene_at_2011_Pokka_GT_Summer_Special_(47).JPG |
| auto-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%D0%A3%D1%81%D0%B0%D0%B4%D1%8C%D0%B1%D0%B0_%D0%9C.%D0%97._%D0%98%D1%88%D0%BC%D0%B5%D0%BC%D1%8F%D1%82%D0%BE%D0%B2%D0%B0,_%D0%B3%D0%BB%D0%B0%D0%B2%D0%BD%D1%8B%D0%B9_%D0%B4%D0%BE%D0%BC,_%D0%B2%D0%B8%D0%B4_%D1%81_%D1%8E%D0%B3%D0%BE-%D0%B2%D0%BE%D1%81%D1%82%D0%BE%D0%BA%D0%B0_(2020).jpg |
| fiets-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Cannnondale_Synapse_Carbon_6_105_2014_002.jpg |
| fiets-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Kotori_Minami_itachari_at_Expo_Dome_court_yard_(30802464856).jpg |
| fiets-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Folding_Pigeon_5BBT_jeh.jpg |
| fiets-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:V%C3%A9lib_Paris.jpg |
| fiets-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Baie_aiguillon_natural_reserve_cyclists_Charente-Maritime.jpg |
| berg-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Muemliswil_Wechten_01.jpg |
| berg-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Kuhm%C3%B6ser_von_S%C3%BCden.jpg |
| berg-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Watch_tower_of_the_dam,_Embalse_de_los_Bermejales,_Andalusia,_Spain.jpg |
| berg-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Cha%C3%AEne_du_Mont_Ida_vue_de_Pha%C3%AFstos_Crete.jpg |
| bos-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Spruce_forest_at_Holma.jpg |
| bos-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:August_2007,_Forest_near_Helsinki_airport_13.jpg |
| bos-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Beech_and_ferns_in_Gullmarsskogen.jpg |
| bos-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Pilgerweg_Hautes_Fagnes_06.jpg |
| stad-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%D8%A2%D9%BE%D8%A7%D8%B1%D8%AA%D9%85%D8%A7%D9%86_%D9%87%D8%A7%DB%8C_%DA%A9%D9%88%D8%B2%D9%88_%D9%88%D8%A7%D9%82%D8%B9_%D8%AF%D8%B1_%D8%B4%D9%87%D8%B1%DA%A9_%D8%A2%D8%B3%D9%85%D8%A7%D9%86_(%D8%B4%D9%87%D8%B1_%D9%BE%D8%B1%D9%86%D8%AF)_%D8%A7%D8%B3%D8%AA%D8%A7%D9%86_%D8%AA%D9%87%D8%B1%D8%A7%D9%86-_%D8%A7%DB%8C%D8%B1%D8%A7%D9%86_-_%D8%B9%DA%A9%D8%A7%D8%B3%DB%8C_%D8%A8%D8%A7_%D9%85%D9%88%D8%A8%D8%A7%DB%8C%D9%84-_%D9%85%D8%B5%D8%B7%D9%81%DB%8C_%D9%85%D8%B9%D8%B1%D8%A7%D8%AC%DB%8C_03.jpg |
| stad-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%D8%A8%D8%B1%D8%AC_%D9%87%D8%A7%DB%8C_%D9%85%D8%B3%DA%A9%D9%88%D9%86%DB%8C_%D8%AF%D8%B1_%D9%85%D9%86%D8%B7%D9%82%D9%87_%DA%A9%D9%88%D8%B2%D9%88_%DB%B6_%D8%B4%D9%87%D8%B1_%D9%BE%D8%B1%D9%86%D8%AF-_%D8%B9%DA%A9%D8%A7%D8%B3%DB%8C_%D8%A8%D8%A7_%D9%85%D9%88%D8%A8%D8%A7%DB%8C%D9%84-_%D9%85%D9%86%D8%B8%D8%B1_%D8%B4%D9%87%D8%B1%DB%8C_09.jpg |
| stad-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%DA%A9%D9%84%D8%A7%D9%86%D8%B4%D9%87%D8%B1_%D9%82%D9%85_%D8%AF%D8%B1_%D8%B3%D8%A7%D9%84_%DB%B1%DB%B3%DB%B8%DB%B5_%D9%80_%D9%86%D9%85%D8%A7%D9%87%D8%A7_%D9%88_%DA%86%D8%B4%D9%85_%D8%A7%D9%86%D8%AF%D8%A7%D8%B2%D9%87%D8%A7_%D9%80_%D8%B7%D8%B1%D8%A7%D8%AD%DB%8C_%D8%B4%D9%87%D8%B1%DB%8C_%D9%80_%D8%B9%DA%A9%D8%A7%D8%B3_%D9%85%D8%B5%D8%B7%D9%81%DB%8C_%D9%85%D8%B9%D8%B1%D8%A7%D8%AC%DB%8C_09.jpg |
| stad-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:National_flag_of_Iran-Qom_City-Photo_by_mustafa_meraji_05.jpg |
| stad-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Roadkill_in_Iran-Qom_City-2011-Social_Documentary-Pardisan_city-photographer_Mostafa_Meraji_03.jpg |
| eten-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Market_display_of_food_crops.jpg |
| eten-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Dishes_at_Sugadaira_Prince_Hotel_(50959).jpg |
| eten-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Cooking_a_paella.jpg |
| eten-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Gozinaki_from_Sunflower_seeds.JPG |
| eten-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Bunch_of_bananas_on_sale.jpg |
| boot-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Fishing_hut,_jetties_and_boats_in_Loddebo.jpg |
| boot-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Rain_over_Holma_marina.jpg |
| boot-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Hong_Kong_skyscrapers_in_a_night_of_typhoon.jpg |
| boot-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Beached_wooden_fishing_boat_leaning_beside_the_lagoon_at_Chacachacare,_Margarita_Island,_Venezuela.jpg |
| zonsondergang-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Juan_Griego_Sunset.jpg |
| zonsondergang-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Tramonto_aprile_2024.jpg |
| zonsondergang-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Red_sunset_behind_trees_in_Brastad_2.jpg |
| zonsondergang-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Anchor_tower_of_overhead_powerline.jpg |
| zonsondergang-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Sunset_with_rising_thunderstorm_from_Spandauer-See-Br%C3%BCcke_2019-06-11_09.jpg |
| anders-bloem-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Yellow_Daisy1.jpg |
| anders-bloem-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Tagetes2.jpg |
| anders-bloem-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Laburnum_anagyroides_Medik._Cytise_-_Aubour_JdP.jpg |
| anders-bloem-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Agave_cocui_flower_spike_in_Bararida_Zoo,_Barquisimeto.jpg |
| anders-bloem-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:20130509Fragaria_vesca1.jpg |
| anders-vogel-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:%DA%A9%D9%84%D8%A7%D8%BA_%D9%87%D8%A7_%D8%AF%D8%B1_%D8%A7%DB%8C%D8%B1%D8%A7%D9%86_-_%D8%B9%DA%A9%D8%B3_%D9%85%D8%B5%D8%B7%D9%81%DB%8C_%D9%85%D8%B9%D8%B1%D8%A7%D8%AC%DB%8C_05.jpg |
| anders-vogel-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:A_duck_014.jpg |
| anders-vogel-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Eisvogel_kingfisher.jpg |
| anders-vogel-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Primobucco_mcgrewi_USNM_PAL_336284_img1.jpg |
| anders-vogel-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Lachm%C3%B6we_(Chroicocephalus_ridibundus)_im_Winterkleid.jpg |
| anders-paard-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:T%C3%AAte_cheval_bai_Narval_Alfort.jpg |
| anders-paard-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Petroglyph_Museum_of_Cholpon-Ata_03.jpg |
| anders-paard-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Petroglyph_Museum_of_Cholpon-Ata_05.jpg |
| anders-paard-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Horse_in_T%C3%A1rcoles_River.jpg |
| anders-paard-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Horses_in_Jeti-%C3%96g%C3%BCz_Rocks.jpg |
| anders-trein-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:JA1271_crossing_the_Otaki_River.jpg |
| anders-trein-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:UT_442.002_en_Cercedilla_durante_el_cierre_de_la_C-9.jpg |
| anders-trein-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Interior_of_a_Piccadilly_Line_Train_(August_2023)_06.jpg |
| anders-trein-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Interior_of_a_Victoria_Line_Train_(August_2023).jpg |
| anders-trein-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:189_113_with_a_freight_train_in_Zeihen.jpg |
| anders-vliegtuig-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:YV2937_Avior_Airlines_Boeing_737-200_in_Maiquetia_Airport.jpg |
| anders-vliegtuig-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Avions_%C3%A0_l%27a%C3%A9roport_de_Madrid_-_2015.JPG |
| anders-vliegtuig-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:ROCAF_Beech_1900C_1904_Display_at_Gangshan_Air_Force_Base_Apron_20170812.jpg |
| anders-vliegtuig-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:PH-BGM_EHAM_2.jpg |
| anders-vliegtuig-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Parked_airplanes_on_Frankfurt_Airport_Landebahn_Nordwest_2020-03-27_09.jpg |
| anders-brug-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Pont_Royal_and_Mus%C3%A9e_d%27Orsay,_Paris_10_July_2020.jpg |
| anders-brug-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:General_Rafael_Urdaneta_Bridge_view_from_the_lake_to_Cabimas_side.jpg |
| anders-brug-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Sanzu_River_bridge_at_Lake_Usori_-_Mount_Osore_-_Mutsu,_Aomori_-_DSC00210.jpg |
| anders-brug-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Rudna--river.jpg |
| anders-brug-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Sch%C3%BCtzefahrbr%C3%BCgg_Aare_bei_M%C3%BCnsingen.jpg |
| anders-kerk-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Church_of_the_virgin_of_the_burgh_Rhodes_14th_century_night.jpg |
| anders-kerk-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Photographs_of_%C3%89glise_Saint-Ignace-de-Loyola_003.jpg |
| anders-kerk-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Parroquia_La_Inmaculada_2.jpg |
| anders-kerk-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Well%27s_Cathedral_27.jpg |
| anders-kerk-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Iglesia_de_Nuestra_Se%C3%B1ora_de_la_Asunci%C3%B3n_(Letur)_(95193).jpg |
| anders-boek-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Photographs_of_%C3%89glise_Saint-Thomas-d%27Aquin,_Qu%C3%A9bec,_Canada_02.jpg |
| anders-boek-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:The_Great_K%26A_Train_Robbery_by_Paul_Leicester_Ford,_Dodd_Mead_and_Company_publisher,_1897,_book_cover_-_Harry_Ransom_Center_-_University_of_Texas_at_Austin_-_DSC08539.jpg |
| anders-boek-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Winter_Book_Club_at_the_Book_Tree_in_the_Park.jpg |
| anders-boek-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Oman_Book_Ancient_3.jpg |
| anders-boek-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Evento_di_Ban_Wiki_edicion_3_-_Flora_y_Fauna_07.jpg |
| anders-klok-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Zimingzhong_for_an_emperor,_c.1770_(1).jpg |
| anders-klok-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Zimingzhong,_1736-95_(1).jpg |
| anders-klok-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Blue_enamel_zimingzhong,_1700s.jpg |
| anders-klok-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Temple_zimingzhong_made_by_James_Upjohn,_1760s_(2).jpg |
| anders-klok-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Zimingzhong_by_three_makers,_1780s_(2).jpg |
| anders-stoel-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Proc%C3%A9dure_de_cr%C3%A9ation_de_chaise_avec_des_cornes.jpg |
| anders-stoel-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Seebr%C3%BCcke_chairs_on_Platz_der_Republik_2020-09-07_16.jpg |
| anders-stoel-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Seebr%C3%BCcke_chairs_on_Platz_der_Republik_2020-09-07_90.jpg |
| anders-stoel-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Seebr%C3%BCcke_chairs_on_Platz_der_Republik_2020-09-07_92.jpg |
| anders-stoel-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Seebr%C3%BCcke_chairs_on_Platz_der_Republik_2020-09-07_124.jpg |
| anders-gitaar-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Gibson_L-3_archtop_guitar_(c.1917,_SN32544)_by_Gibson_Mandolin-Guitar_Manufacturing_Co.,_Ltd.,_America._In_the_Metropolitan_Museum_of_Art_(Accession_Number_2013.130a%E2%80%93c).jpg |
| anders-gitaar-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Vox_Valvetronix_AD100VT_half_stack_amp_and_Fender_Telecaster_guitar_02.jpg |
| anders-gitaar-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Lyon_2e_-_Hard_Rock_Cafe,_guitare_Fender_Telecaster_ayant_appartenu_%C3%A0_The_Who,_sign%C3%A9e_par_Pete_Townshend_et_John_Entwistle.jpg |
| anders-gitaar-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Gibson_Guitar_Of_The_Week_14_Les_Paul_Classic_Antique_2007_Iced_Tea_Burst.jpg |
| anders-gitaar-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Mini_souvenir_guitars.jpg |
| anders-insect-1.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Dragonfly_19.jpg |
| anders-insect-2.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Brauner_Grash%C3%BCpfer_Larve_(Juli_2024)_1.jpg |
| anders-insect-3.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Glow_bug.jpg |
| anders-insect-4.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Hoplia.jpg |
| anders-insect-5.jpg | CC0 1.0 (public domain dedication) | https://commons.wikimedia.org/wiki/File:Gemeine_Wiesenwanze,_Weibchen_(Juli_2024).jpg |
