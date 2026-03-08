# import the necessary packages
#from keras.preprocessing.image import img_to_array
from tensorflow.keras.preprocessing.image import img_to_array
from keras.applications import imagenet_utils
from PIL import Image
import numpy as np
import settings
import helpers
import redis_logger
import flask
import redis
import uuid
import json
import io

# initialize our Flask application and Redis server
app = flask.Flask(__name__)
db = redis.StrictRedis(host=settings.REDIS_HOST,
	port=settings.REDIS_PORT, password=settings.REDIS_PASSWORD, db=settings.REDIS_DB)

def prepare_image(image, target):
	# if the image mode is not RGB, convert it
	if image.mode != "RGB":
		image = image.convert("RGB")

	# resize the input image and preprocess it
	image = image.resize(target)
	image = img_to_array(image)
	image = np.expand_dims(image, axis=0)
	image = imagenet_utils.preprocess_input(image)

	# return the processed image
	return image

@app.route("/")
def homepage():
	return "Welcome to the PyImageSearch Keras REST API!"

@app.route("/predict", methods=["POST"])
def predict():
	# initialize the data dictionary that will be returned from the
	# view
	data = {"success": False}

	# ensure an image was properly uploaded to our endpoint
	if flask.request.method == "POST":
		redis_logger.log("received POST /predict")
		if flask.request.files.get("image"):
			# read the image in PIL format and prepare it for
			# classification
			image = flask.request.files["image"].read()
			image = Image.open(io.BytesIO(image))
			image = prepare_image(image,
				(settings.IMAGE_WIDTH, settings.IMAGE_HEIGHT))

			# ensure our NumPy array is C-contiguous as well,
			# otherwise we won't be able to serialize it
			image = image.copy(order="C")

			# generate an ID for the classification then add the
			# classification ID + image to the queue
			k = str(uuid.uuid4())
			image = helpers.base64_encode_image(image)
			d = {"id": k, "image": image}

			# subscribe BEFORE pushing work so we don't miss the
			# notification if the model server is very fast
			p = db.pubsub()
			p.psubscribe(f"__keyspace@0__:{k}")

			# push the image onto the work queue
			db.rpush(settings.IMAGE_QUEUE, json.dumps(d))

			# block until we receive the keyspace notification that
			# our result key was SET by the model server
			while True:
				# timeout=settings.CLIENT_SLEEP falls back to a
				# brief poll so we don't wait forever if the
				# notification is missed (worker crash, etc.)
				message = p.get_message(timeout=settings.CLIENT_SLEEP)
				if message and message["type"] == "pmessage":
					# notification received — result is ready
					break

			# fetch the result, clean up, and close the subscription
			output = db.get(k)
			p.punsubscribe()
			p.close()

			if output is not None:
				output = output.decode("utf-8")
				data["predictions"] = json.loads(output)
				db.delete(k)

			# indicate that the request was a success
			data["success"] = True
			redis_logger.log("prediction complete — result returned to client")

	# return the data dictionary as a JSON response
	return flask.jsonify(data)

# for debugging purposes, it's helpful to start the Flask testing
# server (don't use this for production
if __name__ == "__main__":
	print("* Starting web service...")
	redis_logger.log("web server starting")
	app.run()
