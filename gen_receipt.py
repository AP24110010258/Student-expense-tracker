from PIL import Image, ImageDraw

def create_receipt():
    img = Image.new('RGB', (400, 600), color='white')
    d = ImageDraw.Draw(img)
    
    # We will draw a simple receipt. 
    # Since we don't have font files guaranteed, we'll scale up default font heavily or just draw basic text
    # Pillow's default font is small, but the Groq Llama Vision model should still be able to read it if the image is crisp.
    # To make it bigger, let's just make a smaller image and scale it up.
    
    small_img = Image.new('RGB', (200, 300), color='white')
    sd = ImageDraw.Draw(small_img)
    
    sd.text((10, 20), "STARBUCKS", fill=(0,0,0))
    sd.text((10, 40), "-------------------", fill=(0,0,0))
    sd.text((10, 60), "1x Macchiato   $4.50", fill=(0,0,0))
    sd.text((10, 80), "1x Croissant   $3.25", fill=(0,0,0))
    sd.text((10, 100),"-------------------", fill=(0,0,0))
    sd.text((10, 120),"Total:         $7.75", fill=(0,0,0))
    sd.text((10, 160),"Thank you!", fill=(0,0,0))
    
    # Scale up so it looks like a nice big receipt
    final_img = small_img.resize((600, 900), Image.NEAREST)
    final_img.save("sample_receipt.jpg")
    print("Receipt created.")

if __name__ == '__main__':
    create_receipt()
