# Detection test pictures

Real photos for bench-testing the detector without a camera (from Wikimedia Commons,
each under its own free licence: see the file page on commons.wikimedia.org).

| File | Wikimedia Commons page |
| --- | --- |
| cows_aerial1.jpg | File:Starr-180305-0121-Acacia koa-with Pilot Pete aerial view cows in pasture-Kahikinui-Maui (27362379528).jpg |
| cows_aerial2.jpg | File:Starr-180305-0124-Cenchrus clandestinus-aerial view cows pastures-Kahikinui-Maui (40521902194).jpg |
| sheep1.jpg | File:Cologne Germany Flock-of-sheep-01.jpg |
| sheep2.jpg | File:Flock of Sheep near Llanwrtyd Wells - geograph.org.uk - 353202.jpg |
| parking_aerial.jpg | File:Aerial view of an empty car parking lot.jpg |
| parking.jpg | File:Parking lot, Gross-Gerau (P1090665).jpg |
| tractor1.jpg | File:Boy plowing with a tractor at sunset in Don Det, Laos.jpg |
| tractor2.jpg | File:Tractor New Holland T6.165 plowing (Zadobrova, Ljubljana).jpg |
| horses1.jpg | File:Horses grazing at Trunkol meadow, Jammu and Kashmir, India.jpg |
| horses2.jpg | File:Horses grazing at Trunkol meadow, Jammu and Kashmir, India (crop).jpg |
| trucks1.jpg | File:Cement mixer trucks in the Philippines Highway 33.jpg |
| truck2.jpg | File:PK Truck on N-5 near Thatta asv2020-02 img2.jpg |

Run on the Pi (a copy is in `~/silm_testimgs`):

```bash
cd ~/onboard && ~/silm-venv/bin/python tools/eval_model.py --model models/coco_ssd_mobilenet_v1_quant.tflite --labels models/coco_labels.txt --images ~/silm_testimgs --out ~/silm_testimgs/out --score 0.4
```
